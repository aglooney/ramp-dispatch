"""Edit the settings below, then run: python simulate.py"""
import csv
import json
from pathlib import Path
import numpy as np
import gurobipy as gp
from gurobipy import GRB

from dispatch import miso_dispatch, proposed_dispatch, laed_dispatch
from pricing import calculate_prices, calculate_payments


# Simulation settings
case = 'miso'                   # 'miso' or 'rts'
look_ahead_minutes = 10         # multiples of five
ramp_factor = 1.0
uncertainty_percent = 1.0       # net-load bound at +10 minutes, not a sampled error
mean_load = 1195.0              # MISO daily mean in MW
dt = 5 / 60                    # hours per dispatch interval
H = look_ahead_minutes // 5
folder = Path(__file__).resolve().parent


# System data and load profile
if case == 'miso':
    names = [f'G{g + 1}' for g in range(10)]
    p_min = np.zeros(10)
    p_max = np.array([22, 170, 85, 230, 613, 686, 45, 50, 260, 400])
    ramp_up = np.array([7.5, 17.5, 7.5, 7.5, 37.5, 10, 10, 5, 5, 12.5])
    ramp_down = ramp_up.copy()
    marginal_cost = np.array([185, 30, 55, 15, 20, 19.5, 48, 60, 57, 50])
    cost_lines = [[[c, 0]] for c in marginal_cost]

    profile = np.genfromtxt(folder / 'data/miso_profile.csv', delimiter=',', names=True)
    load = np.interp(np.arange(288 + max(H, 2)) / 12, profile['x'], profile['y1'])
    load *= mean_load / load[:288].mean()
    steps, start_hour = 288, 0

    # Initial economic dispatch, before applying the rolling ramp constraints
    initial = np.zeros(10)
    remaining = load[0]
    for g in np.argsort(marginal_cost):
        initial[g] = min(p_max[g], remaining)
        remaining -= initial[g]

if case == 'rts':
    data = json.loads((folder / 'data/rts_case.json').read_text())
    names = [u['name'] for u in data['units']]
    p_min = np.array([u['minimum'] for u in data['units']])
    p_max = np.array([u['maximum'] for u in data['units']])
    ramp_up = np.array([u['ramp_up'] for u in data['units']])
    ramp_down = np.array([u['ramp_down'] for u in data['units']])
    cost_lines = [u['cost_lines'] for u in data['units']]
    load = np.array(data['demand'])
    initial = np.array(data['initial'])
    steps, start_hour = 72, 15

ramp_up = ramp_factor * ramp_up
ramp_down = ramp_factor * ramp_down
G = range(len(names))
tie_weights = np.random.default_rng(20261130).uniform(0.5, 1.5, len(names))


# Rolling dispatch: implement only the current interval, then move the window.
dispatch_rows, price_rows, summary_rows = [], [], []
methods = [('miso', miso_dispatch), ('proposed', proposed_dispatch), ('laed', laed_dispatch)]
for name, dispatch in methods:
    previous = initial.copy()
    completed = 0
    for t in range(steps):
        forecast = load[t:t + H + 1]
        # Re-anchor the bounds to this clearing's ten-minute-ahead forecast.
        error = uncertainty_percent / 100 * load[t + 2] * np.sqrt(np.arange(1, H + 1) / 2)
        model, P, balance, products, quantities = dispatch(
            p_min, p_max, ramp_up, ramp_down, cost_lines, previous, forecast, error, dt)
        model.optimize()
        status = model.Status
        if status != GRB.OPTIMAL:
            print(f'{name}: stopped at interval {t}, solver status {status}')
            model.dispose()
            break

        energy_price, product_prices = calculate_prices(balance, products, dt)

        # Keep the minimum cost fixed; choose consistently among tied dispatches.
        objective = model.getObjective()
        model.addConstr(objective == model.ObjVal)
        model.setObjective(gp.quicksum(tie_weights[g] * P[g] for g in G))
        model.optimize()

        output = np.array([P[g].X for g in G])
        energy_payment, product_payment = calculate_payments(
            output, energy_price, product_prices, quantities, dt)
        costs = np.array([dt * max(s * output[g] + b for s, b in cost_lines[g]) for g in G])

        hour = start_hour + t / 12
        for g in G:
            dispatch_rows.append(dict(
                method=name, hour=hour, unit=names[g], output_mw=output[g],
                energy_price_per_mwh=energy_price, energy_revenue=energy_payment[g],
                product_revenue=product_payment[g], production_cost=costs[g],
                profit=energy_payment[g] + product_payment[g] - costs[g]))
        for product, price in product_prices.items():
            price_rows.append(dict(
                method=name, hour=hour, product=product, price_per_mw_interval=price,
                requirement_mw=products[product].RHS))

        previous = output
        completed += 1
        model.dispose()
    print(f'{name}: {completed}/{steps} intervals')
    rows = [row for row in dispatch_rows if row['method'] == name]
    summary_rows.append(dict(
        method=name, case=case, look_ahead_minutes=look_ahead_minutes,
        ramp_factor=ramp_factor, uncertainty_percent=uncertainty_percent,
        uncertainty_reference='rolling_10min_net_load_forecast', dt_hours=dt, start_hour=start_hour,
        planned_intervals=steps, completed_intervals=completed, solver_status=status,
        production_cost_on_solved_intervals=sum(row['production_cost'] for row in rows),
        energy_revenue_on_solved_intervals=sum(row['energy_revenue'] for row in rows),
        product_revenue_on_solved_intervals=sum(row['product_revenue'] for row in rows),
        profit_on_solved_intervals=sum(row['profit'] for row in rows)))


# Save dispatch, prices, and payments.
output_folder = folder / 'output' / f'{case}_{look_ahead_minutes}min_ramp{ramp_factor:g}_error{uncertainty_percent:g}'
output_folder.mkdir(parents=True, exist_ok=True)
# Save the exact fleet and starting output for separate LOC calculations.
inputs = dict(names=names, p_min=p_min.tolist(), p_max=p_max.tolist(),
              ramp_up=ramp_up.tolist(), ramp_down=ramp_down.tolist(), initial=initial.tolist(),
              cost_lines=[[[float(s), float(b)] for s, b in lines] for lines in cost_lines])
(output_folder / 'inputs.json').write_text(json.dumps(inputs, indent=2) + '\n')
with (output_folder / 'forecasts.csv').open('w', newline='') as f:
    writer = csv.DictWriter(f, fieldnames=[
        'hour', 'lead_minutes', 'net_load_forecast_mw', 'uncertainty_half_width_mw'])
    writer.writeheader()
    for t in range(steps):
        for tau in range(H + 1):
            writer.writerow(dict(
                hour=start_hour + t / 12, lead_minutes=5 * tau,
                net_load_forecast_mw=load[t + tau],
                uncertainty_half_width_mw=uncertainty_percent / 100 * load[t + 2] * np.sqrt(tau / 2)))
with (output_folder / 'dispatch.csv').open('w', newline='') as f:
    writer = csv.DictWriter(f, fieldnames=[
        'method', 'hour', 'unit', 'output_mw', 'energy_price_per_mwh',
        'energy_revenue', 'product_revenue', 'production_cost', 'profit'])
    writer.writeheader()
    writer.writerows(dispatch_rows)
with (output_folder / 'product_prices.csv').open('w', newline='') as f:
    writer = csv.DictWriter(f, fieldnames=[
        'method', 'hour', 'product', 'price_per_mw_interval', 'requirement_mw'])
    writer.writeheader()
    writer.writerows(price_rows)
with (output_folder / 'summary.csv').open('w', newline='') as f:
    writer = csv.DictWriter(f, fieldnames=list(summary_rows[0]))
    writer.writeheader()
    writer.writerows(summary_rows)
print(f'Saved {output_folder}')
