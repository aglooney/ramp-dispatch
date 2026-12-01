"""Price-taking ex-post LOC and a rolling ten-minute ex-ante LOC estimate."""
import json
from pathlib import Path
import numpy as np
import pandas as pd
import gurobipy as gp
from gurobipy import GRB


# Settings: read existing dispatch runs; the market is not cleared again.
run_names = ['miso_10min_ramp1_error1', 'rts_10min_ramp1_error1']
price_error_percents = [0, 20]       # add 5, 10, 40 for a larger sensitivity
forecast_replications = 4
forecast_seed = 2026113004
price_floor_per_mwh = 10.0
forecast_persistence = 0.7
folder = Path(__file__).resolve().parent


def capability_values(output, p_min, p_max, ramp_up, ramp_down, H):
    """Credited MW at a candidate output, using the same product definitions."""
    up = {tau: np.minimum(p_max - output, tau * ramp_up) for tau in range(1, H + 1)}
    down = {tau: np.minimum(output - p_min, tau * ramp_down) for tau in range(1, H + 1)}
    values = {}
    for tau in range(1, H + 1):
        values[f'up_endpoint_{tau}'] = up[tau]
        values[f'down_endpoint_{tau}'] = down[tau]
        if tau >= 2:
            values[f'up_transition_{tau}'] = np.minimum(ramp_up, up[tau] + down[tau - 1])
            values[f'down_transition_{tau}'] = np.minimum(ramp_down, down[tau] + up[tau - 1])
            values[f'range_{tau}'] = np.minimum(ramp_up + ramp_down, up[tau] + down[tau])
    return values


def best_response(p_min, p_max, ramp_up, ramp_down, cost_lines, initial,
                  prices, product_keys, H, dt, current_instruction=None):
    """One supplier's profit maximization at given prices; no system balance."""
    T = range(len(prices))
    W = range(1, H + 1)
    model = gp.Model('supplier')
    model.Params.OutputFlag = 0
    model.Params.Method = 1
    model.Params.FeasibilityTol = 1e-8
    model.Params.OptimalityTol = 1e-8
    P = model.addVars(T, lb=p_min, ub=p_max, name='P')
    C = model.addVars(T, lb=-GRB.INFINITY, name='C')
    objective = gp.LinExpr()
    for t in T:
        last = initial if t == 0 else P[t - 1]
        model.addConstr(P[t] - last <= ramp_up)
        model.addConstr(last - P[t] <= ramp_down)
        for slope, intercept in cost_lines:
            model.addConstr(C[t] >= dt * (slope * P[t] + intercept))
        objective += prices[t, 0] * P[t] - C[t]

        if np.any(prices[t, 1:] > 0):
            up = model.addVars(W)
            down = model.addVars(W)
            for tau in W:
                model.addConstr(up[tau] <= p_max - P[t])
                model.addConstr(down[tau] <= P[t] - p_min)
                last_up = up[tau - 1] if tau > 1 else 0
                last_down = down[tau - 1] if tau > 1 else 0
                model.addConstr(up[tau] - last_up >= 0)
                model.addConstr(up[tau] - last_up <= ramp_up)
                model.addConstr(down[tau] - last_down >= 0)
                model.addConstr(down[tau] - last_down <= ramp_down)
            for j, key in enumerate(product_keys):
                if prices[t, j + 1] == 0:
                    continue
                kind, tau = key.rsplit('_', 1)
                tau = int(tau)
                if kind == 'up_endpoint':
                    credit = up[tau]
                elif kind == 'down_endpoint':
                    credit = down[tau]
                else:
                    credit = model.addVar()
                    if kind == 'up_transition':
                        model.addConstr(credit <= ramp_up)
                        model.addConstr(credit <= up[tau] + down[tau - 1])
                    elif kind == 'down_transition':
                        model.addConstr(credit <= ramp_down)
                        model.addConstr(credit <= down[tau] + up[tau - 1])
                    else:
                        model.addConstr(credit <= ramp_up + ramp_down)
                        model.addConstr(credit <= up[tau] + down[tau])
                objective += prices[t, j + 1] * credit

    model.setObjective(objective, GRB.MAXIMIZE)
    model.optimize()
    optimum = model.ObjVal
    if current_instruction is not None:
        # Among equally profitable choices, stay closest to the current instruction.
        model.addConstr(objective == optimum)
        distance = model.addVar()
        model.addConstr(distance >= P[0] - current_instruction)
        model.addConstr(distance >= current_instruction - P[0])
        model.setObjective(distance, GRB.MINIMIZE)
        model.optimize()
    output = np.array([P[t].X for t in T])
    model.dispose()
    return output, optimum


def realized_profit(output, prices, product_keys, p_min, p_max, ramp_up, ramp_down, cost_lines, H, dt):
    cost = dt * np.max([s * output + b for s, b in cost_lines], axis=0)
    profit = prices[:, 0] * output - cost
    capabilities = capability_values(output, p_min, p_max, ramp_up, ramp_down, H)
    for j, key in enumerate(product_keys):
        profit += prices[:, j + 1] * capabilities[key]
    return float(profit.sum())


def price_forecast(actual, t, shocks, fraction, active, signs, dt):
    """Only current/+5/+10-minute signals; current prices are observed exactly."""
    forecast = actual[t:min(t + 3, len(actual))].copy()
    for h in range(1, len(forecast)):
        primitive = actual[t + h].copy()
        primitive[0] -= primitive[1:] @ signs
        scale = np.maximum(abs(primitive), dt * price_floor_per_mwh)
        prediction = primitive + fraction * np.sqrt(h / 2) * scale * shocks[t, h - 1]
        prediction[1:] = np.maximum(0, prediction[1:]) * active
        prediction[0] += prediction[1:] @ signs
        forecast[h] = prediction
    return forecast


for run_name in run_names:
    run_folder = folder / 'output' / run_name
    dispatch = pd.read_csv(run_folder / 'dispatch.csv')
    product_prices = pd.read_csv(run_folder / 'product_prices.csv')
    summary = pd.read_csv(run_folder / 'summary.csv').set_index('method')
    inputs = json.loads((run_folder / 'inputs.json').read_text())
    names = inputs['names']
    dt = float(summary.iloc[0]['dt_hours'])
    H = int(summary.iloc[0]['look_ahead_minutes']) // 5
    K = int(summary['completed_intervals'].min())
    if K == 0:
        print(f'{run_name}: no intervals solved by all three methods; skipping LOC.')
        continue

    # Use the common solved prefix so all methods are evaluated for the same time.
    product_keys = []
    for tau in range(1, H + 1):
        product_keys += [f'up_endpoint_{tau}', f'down_endpoint_{tau}']
        if tau >= 2:
            product_keys += [f'up_transition_{tau}', f'down_transition_{tau}', f'range_{tau}']
    signs = np.array([1 if key.startswith('up_endpoint') else
                      -1 if key.startswith('down_endpoint') else 0 for key in product_keys])
    rng = np.random.default_rng(forecast_seed)
    shocks = rng.normal(size=(forecast_replications, K, 2, 1 + len(product_keys)))
    for t in range(1, K):
        shocks[:, t] = (forecast_persistence * shocks[:, t - 1]
                        + np.sqrt(1 - forecast_persistence**2) * shocks[:, t])

    unit_rows, path_rows = [], []
    for method in ['miso', 'proposed', 'laed']:
        rows = dispatch[dispatch['method'] == method]
        scheduled = rows.pivot(index='hour', columns='unit', values='output_mw')[names].iloc[:K]
        rows = rows[rows['hour'].isin(scheduled.index)]
        energy = rows.groupby('hour')['energy_price_per_mwh'].first().to_numpy() * dt
        products = product_prices[product_prices['method'] == method]
        caps = products.pivot(index='hour', columns='product', values='price_per_mw_interval')
        caps = caps.reindex(index=scheduled.index, columns=product_keys).fillna(0).clip(lower=0)
        actual = np.column_stack([energy, caps.to_numpy()])  # all prices now $/MW/interval
        active = np.array([key in products['product'].values for key in product_keys])
        baseline = rows.groupby('unit')['profit'].sum().reindex(names).to_numpy()
        forecast_sets = []
        for percent in price_error_percents:
            for rep in range(1 if percent == 0 else forecast_replications):
                forecasts = [price_forecast(actual, t, shocks[rep], percent / 100, active, signs, dt)
                             for t in range(K)]
                forecast_sets.append((percent, rep, forecasts))

        for g, unit in enumerate(names):
            p_min, p_max = inputs['p_min'][g], inputs['p_max'][g]
            ramp_up, ramp_down = inputs['ramp_up'][g], inputs['ramp_down'][g]
            cost_lines, initial = inputs['cost_lines'][g], inputs['initial'][g]
            target = scheduled[unit].to_numpy()

            # Ex-post LOC: optimize the whole realized price path with hindsight.
            hindsight, best_profit = best_response(
                p_min, p_max, ramp_up, ramp_down, cost_lines, initial, actual, product_keys, H, dt)
            ex_post_loc = max(0, best_profit - baseline[g])
            for t in range(K):
                path_rows.append(dict(method=method, unit=unit, policy='ex_post', price_error_percent=0,
                                      replication=0, hour=scheduled.index[t], output_mw=hindsight[t]))

            # Ex-ante estimate: replan every five minutes from the supplier's own output.
            for percent, rep, forecasts in forecast_sets:
                output = np.empty(K)
                previous = initial
                for t in range(K):
                    plan, _ = best_response(p_min, p_max, ramp_up, ramp_down, cost_lines, previous,
                                             forecasts[t], product_keys, H, dt, target[t])
                    output[t] = plan[0]
                    previous = output[t]
                    path_rows.append(dict(method=method, unit=unit, policy='ex_ante', price_error_percent=percent,
                                          replication=rep, hour=scheduled.index[t], output_mw=output[t]))
                profit = realized_profit(output, actual, product_keys, p_min, p_max,
                                         ramp_up, ramp_down, cost_lines, H, dt)
                unit_rows.append(dict(
                    method=method, unit=unit, price_error_percent=percent, replication=rep,
                    evaluated_intervals=K, planned_intervals=int(summary.iloc[0]['planned_intervals']),
                    supplier_look_ahead_minutes=10, market_look_ahead_minutes=5 * H,
                    baseline_profit=baseline[g], hindsight_profit=best_profit, ex_post_loc=ex_post_loc,
                    forecast_policy_profit=profit, ex_ante_loc_estimate=profit - baseline[g]))
        print(f'{run_name}: {method} LOC finished ({K} intervals)', flush=True)

    loc_folder = run_folder / 'loc'
    loc_folder.mkdir(parents=True, exist_ok=True)
    results = pd.DataFrame(unit_rows)
    results.to_csv(loc_folder / 'loc_by_generator.csv', index=False)
    pd.DataFrame(path_rows).to_csv(loc_folder / 'supplier_dispatch.csv', index=False)
    money_columns = ['baseline_profit', 'hindsight_profit', 'ex_post_loc',
                     'forecast_policy_profit', 'ex_ante_loc_estimate']
    totals = results.groupby(['method', 'price_error_percent', 'replication'])[money_columns].sum().reset_index()
    totals.to_csv(loc_folder / 'loc_by_replication.csv', index=False)
    means = totals.groupby(['method', 'price_error_percent'])[money_columns].mean()
    means['replications'] = totals.groupby(['method', 'price_error_percent']).size()
    means['evaluated_intervals'] = K
    means['planned_intervals'] = int(summary.iloc[0]['planned_intervals'])
    means.to_csv(loc_folder / 'loc_summary.csv')
    settings = dict(run_name=run_name, price_error_percents=price_error_percents,
                    forecast_replications=forecast_replications, forecast_seed=forecast_seed,
                    price_floor_per_mwh=price_floor_per_mwh, forecast_persistence=forecast_persistence,
                    supplier_look_ahead_minutes=10, evaluated_intervals=K)
    (loc_folder / 'settings.json').write_text(json.dumps(settings, indent=2) + '\n')
    print(means[['ex_post_loc', 'ex_ante_loc_estimate']].round(2).to_string(), flush=True)
    print(f'Saved {loc_folder}', flush=True)
