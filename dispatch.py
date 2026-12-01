"""Build the three dispatch models. Solve them in simulate.py."""
import gurobipy as gp
from gurobipy import GRB


def miso_dispatch(p_min, p_max, ramp_up, ramp_down, cost_lines,
                  previous, load, error, dt):
    """Single-interval dispatch with one upward product at the horizon endpoint."""
    G = range(len(p_max))
    H = len(load) - 1
    model = gp.Model('miso')
    model.Params.OutputFlag = 0
    model.Params.Method = 1
    model.Params.FeasibilityTol = 1e-8
    model.Params.OptimalityTol = 1e-8

    # Variables and current production cost
    P = model.addVars(G, lb=p_min, ub=p_max, name='P')
    C = model.addVars(G, lb=-GRB.INFINITY, name='C')
    r_up = model.addVars(G, name='r_up')
    for g in G:
        for slope, intercept in cost_lines[g]:
            model.addConstr(C[g] >= dt * (slope * P[g] + intercept))
    model.setObjective(gp.quicksum(C[g] for g in G), GRB.MINIMIZE)

    # Current balance and physical ramp limits
    balance = model.addConstr(gp.quicksum(P[g] for g in G) == load[0])
    for g in G:
        model.addConstr(P[g] - previous[g] <= ramp_up[g])
        model.addConstr(previous[g] - P[g] <= ramp_down[g])

    # Upward capability at the final look-ahead interval
    for g in G:
        model.addConstr(r_up[g] <= p_max[g] - P[g])
        model.addConstr(r_up[g] <= H * ramp_up[g])
    name = f'up_endpoint_{H}'
    requirement = max(0, load[H] - load[0] + error[H - 1])
    products = {name: model.addConstr(gp.quicksum(r_up[g] for g in G) >= requirement)}
    quantities = {name: [r_up[g] for g in G]}
    return model, P, balance, products, quantities


def proposed_dispatch(p_min, p_max, ramp_up, ramp_down, cost_lines,
                      previous, load, error, dt):
    """Single-interval dispatch with endpoint, transition, and range products."""
    G = range(len(p_max))
    H = len(load) - 1
    W = range(1, H + 1)
    model = gp.Model('proposed')
    model.Params.OutputFlag = 0
    model.Params.Method = 1
    model.Params.FeasibilityTol = 1e-8
    model.Params.OptimalityTol = 1e-8

    # Variables and current production cost
    P = model.addVars(G, lb=p_min, ub=p_max, name='P')
    C = model.addVars(G, lb=-GRB.INFINITY, name='C')
    r_up = model.addVars(G, W, name='r_up')
    r_down = model.addVars(G, W, name='r_down')
    for g in G:
        for slope, intercept in cost_lines[g]:
            model.addConstr(C[g] >= dt * (slope * P[g] + intercept))
    model.setObjective(gp.quicksum(C[g] for g in G), GRB.MINIMIZE)

    # Current balance and physical ramp limits
    balance = model.addConstr(gp.quicksum(P[g] for g in G) == load[0])
    for g in G:
        model.addConstr(P[g] - previous[g] <= ramp_up[g])
        model.addConstr(previous[g] - P[g] <= ramp_down[g])

    # Headroom, footroom, and growth of capability across the window
    for g in G:
        for tau in W:
            model.addConstr(r_up[g, tau] <= p_max[g] - P[g])
            model.addConstr(r_down[g, tau] <= P[g] - p_min[g])
            last_up = r_up[g, tau - 1] if tau > 1 else 0
            last_down = r_down[g, tau - 1] if tau > 1 else 0
            model.addConstr(r_up[g, tau] - last_up >= 0)
            model.addConstr(r_up[g, tau] - last_up <= ramp_up[g])
            model.addConstr(r_down[g, tau] - last_down >= 0)
            model.addConstr(r_down[g, tau] - last_down <= ramp_down[g])

    products, quantities = {}, {}
    for tau in W:
        # Directional endpoints at every future interval
        up_name = f'up_endpoint_{tau}'
        down_name = f'down_endpoint_{tau}'
        products[up_name] = model.addConstr(
            gp.quicksum(r_up[g, tau] for g in G)
            >= max(0, load[tau] - load[0] + error[tau - 1]))
        products[down_name] = model.addConstr(
            gp.quicksum(r_down[g, tau] for g in G)
            >= max(0, load[0] - load[tau] + error[tau - 1]))
        quantities[up_name] = [r_up[g, tau] for g in G]
        quantities[down_name] = [r_down[g, tau] for g in G]

        if tau >= 2:
            # Credits are bounded by both ramp rates and available excursions.
            q_up = model.addVars(G, name=f'q_up_{tau}')
            q_down = model.addVars(G, name=f'q_down_{tau}')
            q_range = model.addVars(G, name=f'q_range_{tau}')
            for g in G:
                model.addConstr(q_up[g] <= ramp_up[g])
                model.addConstr(q_up[g] <= r_up[g, tau] + r_down[g, tau - 1])
                model.addConstr(q_down[g] <= ramp_down[g])
                model.addConstr(q_down[g] <= r_down[g, tau] + r_up[g, tau - 1])
                model.addConstr(q_range[g] <= ramp_up[g] + ramp_down[g])
                model.addConstr(q_range[g] <= r_up[g, tau] + r_down[g, tau])

            up_name = f'up_transition_{tau}'
            down_name = f'down_transition_{tau}'
            range_name = f'range_{tau}'
            width = error[tau - 1] + error[tau - 2]
            products[up_name] = model.addConstr(
                gp.quicksum(q_up[g] for g in G)
                >= max(0, load[tau] - load[tau - 1] + width))
            products[down_name] = model.addConstr(
                gp.quicksum(q_down[g] for g in G)
                >= max(0, load[tau - 1] - load[tau] + width))
            products[range_name] = model.addConstr(
                gp.quicksum(q_range[g] for g in G) >= 2 * error[tau - 1])
            quantities[up_name] = [q_up[g] for g in G]
            quantities[down_name] = [q_down[g] for g in G]
            quantities[range_name] = [q_range[g] for g in G]

    return model, P, balance, products, quantities


def laed_dispatch(p_min, p_max, ramp_up, ramp_down, cost_lines,
                  previous, load, error, dt, current_cost_only=False):
    """Adaptive robust LAED: current cost plus worst-case total future cost."""
    G = range(len(p_max))
    H = len(load) - 1

    # Build a causal tree: each node branches to the next low/high load.
    # Scenarios with the same observed history share the same dispatch.
    parent = {}
    demand = {0: load[0]}
    path = {0: []}
    frontier = [0]
    for tau in range(1, H + 1):
        children = []
        future_loads = [load[tau]] if error[tau - 1] == 0 else [
            load[tau] - error[tau - 1], load[tau] + error[tau - 1]]
        for node in frontier:
            for future_load in future_loads:
                child = len(demand)
                parent[child] = node
                demand[child] = future_load
                path[child] = path[node] + [child]
                children.append(child)
        frontier = children

    model = gp.Model('laed')
    model.Params.OutputFlag = 0
    model.Params.Method = 1
    model.Params.FeasibilityTol = 1e-8
    model.Params.OptimalityTol = 1e-8

    # Dispatch and production cost at each node
    P, C, balances = {}, {}, {}
    for node in demand:
        for g in G:
            P[g, node] = model.addVar(lb=p_min[g], ub=p_max[g], name=f'P_{g}_{node}')
            C[g, node] = model.addVar(lb=-GRB.INFINITY, name=f'C_{g}_{node}')
            for slope, intercept in cost_lines[g]:
                model.addConstr(C[g, node] >= dt * (slope * P[g, node] + intercept))
            last = previous[g] if node == 0 else P[g, parent[node]]
            model.addConstr(P[g, node] - last <= ramp_up[g])
            model.addConstr(last - P[g, node] <= ramp_down[g])
        balances[node] = model.addConstr(
            gp.quicksum(P[g, node] for g in G) == demand[node])

    # The future cost is the largest cumulative cost along any tree path.
    objective = gp.quicksum(C[g, 0] for g in G)
    if not current_cost_only:
        worst_future_cost = model.addVar(lb=-GRB.INFINITY, name='worst_future_cost')
        for leaf in frontier:
            model.addConstr(worst_future_cost >= gp.quicksum(
                C[g, node] for node in path[leaf] for g in G))
        objective += worst_future_cost
    model.setObjective(objective, GRB.MINIMIZE)

    current_output = {g: P[g, 0] for g in G}
    return model, current_output, balances[0], {}, {}
