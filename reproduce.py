"""Reproduce the final report's five figures, three tables, and solve timings."""
import argparse
import json
from pathlib import Path
import platform
import subprocess
import time

import numpy as np
import pandas as pd
import pyomo.environ as pyo
from scipy.spatial import ConvexHull

from dispatch import DT, build_dispatch, clear, solve, supplier_profit

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / 'results'
METHODS = ['miso', 'proposed', 'laed']
LOC_SETTINGS = [(.90, 1), (.92, 1), (.92, 2),
                (.95, 1), (.95, 2), (1.25, 1), (1.25, 3)]


def inputs(ramp):
    source = json.loads((ROOT / 'data/rts_case.json').read_text())
    units = source['units']
    data = dict(names=[u['name'] for u in units],
                p_min=[u['minimum'] for u in units], p_max=[u['maximum'] for u in units],
                ramp_up=[ramp * u['ramp_up'] for u in units],
                ramp_down=[ramp * u['ramp_down'] for u in units],
                cost_lines=[u['cost_lines'] for u in units], initial=source['initial'])
    return data, np.array(source['demand'])


def rolling(minutes, ramp, uncertainty, methods=METHODS):
    H = minutes // 5
    data, demand = inputs(ramp)
    run = RESULTS / f'rts_{minutes}min_ramp{ramp:g}_error{uncertainty:g}'
    run.mkdir(parents=True, exist_ok=True)
    rows, price_rows, summaries, continuations = [], [], [], []
    # The final report used the usual presolve for the robust LOC runs and
    # disabled dual reductions for the deterministic horizon-price study.
    reductions = 1 if uncertainty else 0
    for method in methods:
        previous = np.array(data['initial'])
        max_violation = 0.0
        tiebreak_retry_hours = []
        for k in range(72):
            forecast = demand[k:k + H + 1]
            error = uncertainty / 100 * demand[k + 2] * np.sqrt(np.arange(1, H + 1) / 2)
            model = build_dispatch(method, data, previous, forecast, error)
            output, energy, prices, payments = clear(model, dual_reductions=reductions)
            if model.tiebreak_retried:
                tiebreak_retry_hours.append(15 + k / 12)
            violation = max(0., abs(output.sum() - demand[k]),
                np.max(output - data['p_max']), np.max(np.array(data['p_min']) - output),
                np.max(output - previous - data['ramp_up']),
                np.max(previous - output - data['ramp_down']))
            if violation > 1e-6:
                raise RuntimeError(f'{run.name}, {method}, interval {k}: physical violation {violation}')
            max_violation = max(max_violation, float(violation))
            if method == 'proposed' and uncertainty == 0:
                # Check explicit future generation, independently of the product constraints.
                physical = build_dispatch('laed', data, previous, forecast, error)
                for g, p in physical.current.items():
                    p.fix(output[g], skip_validation=True)
                physical.objective.set_value(0)
                feasible = solve(physical, dual_reductions=0, allow_infeasible=True)
                continuations.append(dict(hour=15 + k / 12, physical_continuation=feasible))
            costs = np.array([DT * max(s * output[g] + b for s, b in lines)
                              for g, lines in enumerate(data['cost_lines'])])
            for g, unit in enumerate(data['names']):
                rows.append(dict(method=method, hour=15 + k / 12, unit=unit,
                    output_mw=output[g], energy_price_per_mwh=energy,
                    energy_revenue=DT * energy * output[g], product_revenue=payments[g],
                    production_cost=costs[g], profit=DT * energy * output[g] + payments[g] - costs[g]))
            for key, price in prices.items():
                price_rows.append(dict(method=method, hour=15 + k / 12, product=key,
                    price_per_mw_interval=price, requirement_mw=pyo.value(model.products[key].lower)))
            previous = output
        summaries.append(dict(method=method, completed_intervals=72, max_physical_violation_mw=max_violation,
                              tiebreak_retry_hours=tiebreak_retry_hours))
    dispatch = pd.DataFrame(rows)
    products = pd.DataFrame(price_rows)
    dispatch.to_csv(run / 'dispatch.csv', index=False)
    products.to_csv(run / 'product_prices.csv', index=False)
    if continuations:
        pd.DataFrame(continuations).to_csv(run / 'physical_continuations.csv', index=False)
        print(f'{run.name}: {sum(c["physical_continuation"] for c in continuations)}/72 '
              'proposed dispatches admit a full-horizon physical continuation', flush=True)
    (run / 'settings.json').write_text(json.dumps(dict(look_ahead_minutes=minutes,
        ramp_multiplier=ramp, uncertainty_percent=uncertainty, dual_reductions=reductions,
        completed=summaries), indent=2) + '\n')
    print(f'{run.name}: {", ".join(methods)} completed 72 clearings', flush=True)
    return data, dispatch, products, run


def loc(data, dispatch, products):
    records = []
    for method in METHODS:
        rows = dispatch[dispatch.method.eq(method)]
        energy = rows.groupby('hour').energy_price_per_mwh.first()
        prices = products[products.method.eq(method)].pivot(
            index='hour', columns='product', values='price_per_mw_interval')
        prices = prices.reindex(index=energy.index).fillna(0).clip(lower=0)
        prices = [row.to_dict() for _, row in prices.iterrows()]
        scheduled_profit = rows.groupby('unit').profit.sum()
        for g, unit in enumerate(data['names']):
            best = supplier_profit(data, g, data['initial'][g], energy.to_numpy(), prices)
            difference = best - scheduled_profit[unit]
            if difference < -2e-4:
                raise RuntimeError(f'{method}/{unit}: self-scheduling profit below dispatched profit')
            records.append(dict(method=method, unit=unit, dispatched_profit=scheduled_profit[unit],
                self_scheduling_profit=best, ex_post_loc=max(0., difference)))
    return pd.DataFrame(records)


def feasible_slice(data, dispatch):
    demand = inputs(.95)[1]
    k, ids = 23, [data['names'].index(u) for u in ['223_STEAM_3', '216_STEAM_1']]
    inherited = dispatch[dispatch.method.eq('proposed') & np.isclose(dispatch.hour, 15 + (k - 1) / 12)]
    previous = inherited.set_index('unit').loc[data['names'], 'output_mw'].to_numpy()
    forecast = demand[k:k + 3]
    error = .02 * demand[k + 2] * np.sqrt(np.arange(1, 3) / 2)
    models, decisions = [], []
    for method in METHODS:
        model = build_dispatch(method, data, previous, forecast, error)
        output, *_ = clear(model)
        # Remove the economic tie-break lock before computing the feasible set.
        model.rows[len(model.rows)].deactivate()
        models.append(model)
        decisions.append(output)
    base = decisions[1]
    differences = np.column_stack([decisions[0] - base, decisions[2] - base])
    plane = differences @ np.linalg.inv(differences[ids])
    vertices = []
    for method, model in zip(METHODS, models):
        for g in range(len(base)):
            if g not in ids:
                model.rows.add(model.current[g] == base[g] + sum(
                    plane[g, j] * (model.current[ids[j]] - base[ids[j]]) for j in range(2)))
        points = np.empty((0, 2))
        directions = np.array([[1, 0], [0, 1], [-1, 0], [0, -1],
                               [1, 1], [1, -1], [-1, 1], [-1, -1]])
        bounds = np.full(len(directions), -np.inf)
        for iteration in range(100):
            candidates = []
            for direction in directions:
                model.objective.set_value(sum(direction[j] * model.current[ids[j]] for j in range(2)))
                model.objective.sense = pyo.maximize
                solve(model)
                candidates.append([pyo.value(model.current[g]) for g in ids])
            candidates = np.array(candidates)
            if np.all(np.sum(directions * candidates, axis=1) <= bounds + 2e-7):
                break
            points = np.unique(np.round(np.vstack([points, candidates]), 9), axis=0)
            hull = ConvexHull(points)
            polygon = points[hull.vertices]
            directions, bounds = hull.equations[:, :2], -hull.equations[:, 2]
        else:
            raise RuntimeError('Feasible-slice boundary search did not converge')
        vertices.extend(dict(method=method, **dict(zip([data['names'][i] for i in ids], xy))) for xy in polygon)
    pd.DataFrame(vertices).to_csv(RESULTS / 'feasible_region_vertices.csv', index=False)
    pd.DataFrame([dict(method=m, **dict(zip(data['names'], p))) for m, p in zip(METHODS, decisions)]).to_csv(
        RESULTS / 'feasible_region_dispatch.csv', index=False)
    (RESULTS / 'feasible_region_settings.json').write_text(json.dumps(dict(hour=15 + k / 12,
        ramp_multiplier=.95, uncertainty_percent=2, inherited_generation=previous.tolist(),
        current_and_future_load=forecast.tolist(), error_half_widths=error.tolist(),
        plane_base=base.tolist(), plane_coefficients=plane.tolist(),
        description='Affine slice; other generator outputs follow the saved plane.'), indent=2) + '\n')


def toy():
    data = dict(p_min=[0.], p_max=[4.5], ramp_up=[2.], ramp_down=[2.], cost_lines=[[[1., 0.]]])
    records = []
    for demand in [[3., 2., 4.], [3., 1., 4.]]:
        record = dict(demand_MW=demand)
        for method in ['standard', 'zhang', 'proposed', 'laed']:
            model = build_dispatch(method, data, [3.], demand, [0., 0.])
            record[method] = solve(model, dual_reductions=0, allow_infeasible=True)
        records.append(record)
    pd.DataFrame([dict(demand=' -> '.join(f'{v:g}' for v in r['demand_MW']),
        **{m: r[m] for m in ['standard', 'zhang', 'proposed', 'laed']}) for r in records]).to_csv(
        RESULTS / 'table_1_reversals.csv', index=False)
    (RESULTS / 'reversal_data.json').write_text(json.dumps(dict(minimum_MW=0, maximum_MW=4.5,
        initial_output_MW=3, ramp_limit_MW_per_interval=2, cases=records), indent=2) + '\n')
    print('Toy reversal classifications solved with all four Pyomo models', flush=True)


def benchmark():
    """Five repetitions of the report's 72-clearing baseline, after one warm-up."""
    data, demand = inputs(.95)
    for method in METHODS:
        clear(build_dispatch(method, data, data['initial'], demand[:3],
                             .02 * demand[2] * np.sqrt(np.arange(1, 3) / 2)))
    rows = []
    rng = np.random.default_rng(20261207)
    for repetition in range(1, 6):
        previous = {m: np.array(data['initial']) for m in METHODS}
        for k in range(72):
            error = .02 * demand[k + 2] * np.sqrt(np.arange(1, 3) / 2)
            for method in rng.permutation(METHODS):
                start = time.perf_counter()
                model = build_dispatch(method, data, previous[method], demand[k:k + 3], error)
                previous[method], energy, _, _ = clear(model)
                elapsed = time.perf_counter() - start
                rows.append(dict(repetition=repetition, method=method, hour=15 + k / 12,
                    primary_solver_ms=1000 * model.primary_solver_seconds,
                    complete_clearing_ms=1000 * elapsed, energy_price_per_mwh=energy))
        print(f'Timing: completed repetition {repetition}/5', flush=True)
    frame = pd.DataFrame(rows)
    frame.to_csv(RESULTS / 'timing_clearings.csv', index=False)
    summary = frame.groupby('method').agg(samples=('primary_solver_ms', 'size'),
        mean_primary_solver_ms=('primary_solver_ms', 'mean'),
        mean_complete_clearing_ms=('complete_clearing_ms', 'mean')).loc[METHODS]
    summary.to_csv(RESULTS / 'timing_summary.csv')
    print(summary.to_string(), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--only', choices=['all', 'toy', 'baseline', 'loc', 'horizons', 'timing'], default='all')
    args = parser.parse_args()
    RESULTS.mkdir(exist_ok=True)
    started = time.perf_counter()
    if args.only in ['all', 'toy']:
        toy()
    if args.only in ['all', 'loc', 'baseline']:
        table = []
        for ramp, uncertainty in (LOC_SETTINGS if args.only != 'baseline' else [(.95, 2)]):
            data, dispatch, products, run = rolling(10, ramp, uncertainty)
            if args.only != 'baseline':
                supplier = loc(data, dispatch, products)
                supplier.to_csv(run / 'loc_by_generator.csv', index=False)
                totals = supplier.groupby('method').ex_post_loc.sum()
                table.append(dict(ramp_multiplier=ramp, uncertainty_percent=uncertainty, **totals.to_dict()))
                print('LOC:', {m: round(totals[m], 2) for m in METHODS}, flush=True)
            if ramp == .95 and uncertainty == 2:
                feasible_slice(data, dispatch)
        if table:
            pd.DataFrame(table).to_csv(RESULTS / 'table_2_loc.csv', index=False)
    if args.only in ['all', 'horizons']:
        prices = []
        for minutes in [5, 15, 30, 45, 60]:
            _, dispatch, _, _ = rolling(minutes, .85, 0, methods=['proposed', 'laed'])
            energy = dispatch.groupby(['hour', 'method']).energy_price_per_mwh.first().unstack()
            for hour, row in energy.iterrows():
                prices.append(dict(horizon_minutes=minutes, hour=hour,
                    proposed_price=row.proposed, laed_price=row.laed,
                    price_difference_per_mwh=row.laed - row.proposed))
        pd.DataFrame(prices).to_csv(RESULTS / 'horizon_price_differences.csv', index=False)
    if args.only in ['all', 'timing']:
        benchmark()
    (RESULTS / 'run_environment.json').write_text(json.dumps(dict(python=platform.python_version(),
        platform=platform.platform(), pyomo=pyo.__version__ if hasattr(pyo, '__version__') else __import__('pyomo').__version__,
        gurobi=subprocess.check_output(['gurobi_cl', '--version'], text=True).splitlines()[0],
        wall_seconds=time.perf_counter() - started, scope=args.only), indent=2) + '\n')
    if args.only in ['all', 'horizons']:
        from plot_results import main as plot
        plot(args.only)


if __name__ == '__main__':
    main()
