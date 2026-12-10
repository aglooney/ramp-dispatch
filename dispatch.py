"""Report models in Pyomo; Gurobi's command-line executable solves the LPs."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

import numpy as np
import pyomo.environ as pyo

DT = 5 / 60


def solve(model, *, dual_reductions=1, allow_infeasible=False,
          presolve=None, feasibility_tolerance=1e-8):
    """Write a Pyomo LP and import gurobi_cl primal/dual JSON results.

    The explicit CLI avoids Pyomo's automatic choice of the Gurobi Python API.
    JSONSolDetail=1 retains every primal value and constraint multiplier.
    """
    executable = shutil.which('gurobi_cl')
    if executable is None:
        raise RuntimeError('Install Gurobi Optimizer and put gurobi_cl on PATH.')
    with tempfile.TemporaryDirectory(prefix='ramp_dispatch_') as directory:
        lp, solution = Path(directory) / 'model.lp', Path(directory) / 'solution.json'
        _, symbol_id = model.write(str(lp), io_options={
            'symbolic_solver_labels': True, 'column_order': model.column_order})
        symbols = model.solutions.symbol_map[symbol_id]
        command = [executable, 'OutputFlag=0', 'LogFile=', 'Method=1', 'Threads=1',
                   f'FeasibilityTol={feasibility_tolerance}', 'OptimalityTol=1e-8',
                   f'DualReductions={dual_reductions}', 'JSONSolDetail=1',
                   f'ResultFile={solution}', str(lp)]
        if presolve is not None:
            command.insert(-1, f'Presolve={presolve}')
        completed = subprocess.run(command, capture_output=True, text=True, check=False)
        if completed.returncode or not solution.exists():
            raise RuntimeError(f'Gurobi failed: {completed.stdout}\n{completed.stderr}')
        result = json.loads(solution.read_text())
        status = result['SolutionInfo']['Status']
        if status == 3 and allow_infeasible:
            return False
        if status != 2:
            raise RuntimeError(f'{model.name}: Gurobi status {status}; no result reported.')
        if max(result['SolutionInfo'].get(key, 0) for key in ['BoundVio', 'ConstrVio']) > 1e-6:
            raise RuntimeError(f'{model.name}: solver returned an excessive primal violation.')
        for variable in result['Vars']:
            symbols.getObject(variable['VarName']).set_value(variable['X'], skip_validation=True)
        model.dual.clear()
        for constraint in result['Constrs']:
            model.dual[symbols.getObject(constraint['ConstrName'])] = constraint['Pi']
        model.optimum = result['SolutionInfo']['ObjVal']
        model.solver_seconds = result['SolutionInfo']['Runtime']
    return True


def current_model(data, previous, load):
    model = pyo.ConcreteModel()
    model.G = pyo.RangeSet(0, len(previous) - 1)
    model.P = pyo.Var(model.G, bounds=lambda m, g: (data['p_min'][g], data['p_max'][g]))
    model.C = pyo.Var(model.G, domain=pyo.Reals)
    model.column_order = list(model.P.values()) + list(model.C.values())
    model.rows = pyo.ConstraintList()
    for g in model.G:
        for slope, intercept in data['cost_lines'][g]:
            model.rows.add(model.C[g] >= DT * (slope * model.P[g] + intercept))
    model.objective = pyo.Objective(expr=sum(model.C.values()))
    model.balance = model.rows.add(sum(model.P.values()) == load[0])
    for g in model.G:
        model.rows.add(model.P[g] - previous[g] <= data['ramp_up'][g])
        model.rows.add(previous[g] - model.P[g] <= data['ramp_down'][g])
    model.current = dict(model.P.items())
    model.products, model.quantities = {}, {}
    model.dual = pyo.Suffix(direction=pyo.Suffix.IMPORT)
    return model


def product_dispatch(data, previous, load, error, kind='proposed'):
    """Endpoint-only, Zhang award-growth, or corrected ramp-product clearing.

    'miso' is the upward-only RTS comparator. 'standard' includes both endpoint
    directions for the deterministic toy. 'zhang' is used only in that toy.
    """
    model = current_model(data, previous, load)
    model.name = kind
    H = len(error)
    leads = [H] if kind in ('miso', 'standard') else list(range(1, H + 1))
    model.r_up = pyo.Var(model.G, leads, domain=pyo.NonNegativeReals)
    model.column_order += list(model.r_up.values())
    if kind != 'miso':
        model.r_down = pyo.Var(model.G, leads, domain=pyo.NonNegativeReals)
        model.column_order += list(model.r_down.values())
    directions = [('up', model.r_up, data['ramp_up'], 1)]
    if kind != 'miso':
        directions.append(('down', model.r_down, data['ramp_down'], -1))
    for g in model.G:
        for tau in leads:
            for direction, awards, ramps, sign in directions:
                room = data['p_max'][g] - model.P[g] if sign == 1 else model.P[g] - data['p_min'][g]
                model.rows.add(awards[g, tau] <= room)
            for direction, awards, ramps, sign in directions:
                if kind in ('miso', 'standard'):
                    model.rows.add(awards[g, tau] <= tau * ramps[g])
                else:
                    last = awards[g, tau - 1] if tau > 1 else 0
                    model.rows.add(awards[g, tau] - last >= 0)
                    model.rows.add(awards[g, tau] - last <= ramps[g])

    transitions = list(range(2, H + 1)) if kind == 'proposed' else []
    model.q_up = pyo.Var(model.G, transitions, domain=pyo.NonNegativeReals)
    model.q_down = pyo.Var(model.G, transitions, domain=pyo.NonNegativeReals)
    range_leads = [tau for tau in transitions if error[tau - 1] > 0]
    model.q_range = pyo.Var(model.G, range_leads, domain=pyo.NonNegativeReals)
    for tau in transitions:
        model.column_order += [model.q_up[g, tau] for g in model.G]
        model.column_order += [model.q_down[g, tau] for g in model.G]
        if tau in range_leads:
            model.column_order += [model.q_range[g, tau] for g in model.G]

    def procure(name, quantities, requirement):
        model.products[name] = model.rows.add(sum(quantities) >= requirement)
        model.quantities[name] = quantities

    for tau in leads:
        for direction, awards, ramps, sign in directions:
            procure(f'{direction}_endpoint_{tau}', [awards[g, tau] for g in model.G],
                    max(0, sign * (load[tau] - load[0]) + error[tau - 1]))
        if kind == 'zhang':
            for direction, awards, ramps, sign in directions:
                model.rows.add(sum(awards[g, tau] - (awards[g, tau - 1] if tau > 1 else 0)
                                   for g in model.G) >= sign * (load[tau] - load[tau - 1]))
        if tau in transitions:
            for g in model.G:
                model.rows.add(model.q_up[g, tau] <= data['ramp_up'][g])
                model.rows.add(model.q_up[g, tau] <= model.r_up[g, tau] + model.r_down[g, tau - 1])
                model.rows.add(model.q_down[g, tau] <= data['ramp_down'][g])
                model.rows.add(model.q_down[g, tau] <= model.r_down[g, tau] + model.r_up[g, tau - 1])
                if tau in range_leads:
                    model.rows.add(model.q_range[g, tau] <= data['ramp_up'][g] + data['ramp_down'][g])
                    model.rows.add(model.q_range[g, tau] <= model.r_up[g, tau] + model.r_down[g, tau])
            width = error[tau - 1] + error[tau - 2]
            procure(f'up_transition_{tau}', [model.q_up[g, tau] for g in model.G],
                    max(0, load[tau] - load[tau - 1] + width))
            procure(f'down_transition_{tau}', [model.q_down[g, tau] for g in model.G],
                    max(0, load[tau - 1] - load[tau] + width))
            if tau in range_leads:
                procure(f'range_{tau}', [model.q_range[g, tau] for g in model.G], 2 * error[tau - 1])
    return model


def laed_dispatch(data, previous, load, error):
    """Causal box-robust LAED; zero widths reduce to deterministic LAED."""
    parent, demand, paths, frontier = {}, {0: load[0]}, {0: []}, [0]
    for tau, width in enumerate(error, start=1):
        children = []
        for node in frontier:
            for future in ([load[tau]] if width == 0 else [load[tau] - width, load[tau] + width]):
                child = len(demand)
                parent[child], demand[child], paths[child] = node, future, paths[node] + [child]
                children.append(child)
        frontier = children
    model = pyo.ConcreteModel(name='laed')
    model.G = pyo.RangeSet(0, len(previous) - 1)
    model.N = pyo.Set(initialize=list(demand))
    model.P = pyo.Var(model.N, model.G, bounds=lambda m, n, g: (data['p_min'][g], data['p_max'][g]))
    model.C = pyo.Var(model.N, model.G, domain=pyo.Reals)
    model.rows = pyo.ConstraintList()
    model.column_order = []
    for node in demand:
        for g in model.G:
            model.column_order += [model.P[node, g], model.C[node, g]]
            for slope, intercept in data['cost_lines'][g]:
                model.rows.add(model.C[node, g] >= DT * (slope * model.P[node, g] + intercept))
            last = previous[g] if node == 0 else model.P[parent[node], g]
            model.rows.add(model.P[node, g] - last <= data['ramp_up'][g])
            model.rows.add(last - model.P[node, g] <= data['ramp_down'][g])
        balance = model.rows.add(sum(model.P[node, g] for g in model.G) == demand[node])
        if node == 0:
            model.balance = balance
    model.worst_future_cost = pyo.Var(domain=pyo.Reals)
    model.column_order.append(model.worst_future_cost)
    for leaf in frontier:
        model.rows.add(model.worst_future_cost >= sum(model.C[node, g] for node in paths[leaf] for g in model.G))
    model.objective = pyo.Objective(expr=sum(model.C[0, g] for g in model.G) + model.worst_future_cost)
    model.current = {g: model.P[0, g] for g in model.G}
    model.products, model.quantities = {}, {}
    model.dual = pyo.Suffix(direction=pyo.Suffix.IMPORT)
    return model


def build_dispatch(method, data, previous, load, error):
    return laed_dispatch(data, previous, load, error) if method == 'laed' else product_dispatch(data, previous, load, error, method)


def clear(model, *, dual_reductions=1):
    """Economic solve, prices, then the report's common dispatch tie-break."""
    solve(model, dual_reductions=dual_reductions)
    model.primary_solver_seconds = model.solver_seconds
    energy = model.dual[model.balance] / DT
    prices = {key: model.dual[row] for key, row in model.products.items()}
    model.rows.add(model.objective.expr == model.optimum)
    weights = np.random.default_rng(20261130).uniform(.5, 1.5, len(model.current))
    model.objective.set_value(sum(weights[g] * p for g, p in model.current.items()))
    model.tiebreak_retried = not solve(model, dual_reductions=dual_reductions, allow_infeasible=True)
    if model.tiebreak_retried:
        # The 45/60-minute cost locks can trigger numerical infeasibility.
        # Retry the same LP; prices were already read from the primary solve.
        solve(model, dual_reductions=dual_reductions, presolve=0, feasibility_tolerance=1e-7)
    output = np.array([pyo.value(p) for p in model.current.values()])
    payments = np.zeros(len(output))
    for key, price in prices.items():
        payments += price * np.array([pyo.value(q) for q in model.quantities[key]])
    return output, energy, prices, payments


def supplier_profit(data, g, initial, energy_prices, capability_prices):
    """Whole-period price-taking self-schedule for the report's ex-post LOC."""
    T = range(len(energy_prices))
    model = pyo.ConcreteModel(name='supplier')
    model.P = pyo.Var(T, bounds=(data['p_min'][g], data['p_max'][g]))
    model.C = pyo.Var(T, domain=pyo.Reals)
    model.awards = pyo.VarList(domain=pyo.NonNegativeReals)
    model.column_order = list(model.P.values()) + list(model.C.values())
    model.rows = pyo.ConstraintList()
    objective = 0
    for t in T:
        last = initial if t == 0 else model.P[t - 1]
        model.rows.add(model.P[t] - last <= data['ramp_up'][g])
        model.rows.add(last - model.P[t] <= data['ramp_down'][g])
        for slope, intercept in data['cost_lines'][g]:
            model.rows.add(model.C[t] >= DT * (slope * model.P[t] + intercept))
        objective += DT * energy_prices[t] * model.P[t] - model.C[t]
        if any(price > 0 for price in capability_prices[t].values()):
            up = {tau: model.awards.add() for tau in [1, 2]}
            down = {tau: model.awards.add() for tau in [1, 2]}
            model.column_order += list(up.values()) + list(down.values())
            for tau in [1, 2]:
                model.rows.add(up[tau] <= data['p_max'][g] - model.P[t])
                model.rows.add(down[tau] <= model.P[t] - data['p_min'][g])
                for awards, ramp in [(up, data['ramp_up'][g]), (down, data['ramp_down'][g])]:
                    last_award = awards[tau - 1] if tau > 1 else 0
                    model.rows.add(awards[tau] - last_award >= 0)
                    model.rows.add(awards[tau] - last_award <= ramp)
            for name, price in capability_prices[t].items():
                if price <= 0:
                    continue
                kind, tau = name.rsplit('_', 1)
                tau = int(tau)
                if kind.endswith('endpoint'):
                    credit = up[tau] if kind.startswith('up') else down[tau]
                else:
                    credit = model.awards.add()
                    model.column_order.append(credit)
                    if kind == 'up_transition':
                        ramp, room = data['ramp_up'][g], up[tau] + down[tau - 1]
                    elif kind == 'down_transition':
                        ramp, room = data['ramp_down'][g], down[tau] + up[tau - 1]
                    else:
                        ramp, room = data['ramp_up'][g] + data['ramp_down'][g], up[tau] + down[tau]
                    model.rows.add(credit <= ramp)
                    model.rows.add(credit <= room)
                objective += price * credit
    model.objective = pyo.Objective(expr=objective, sense=pyo.maximize)
    model.dual = pyo.Suffix(direction=pyo.Suffix.IMPORT)
    solve(model)
    return model.optimum
