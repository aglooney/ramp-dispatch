"""Plot saved runs and an optional RTS feasible slice. Run: python plot_results.py"""
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt


# Plot settings: choose an output folder from simulate.py.
run_name = 'miso_10min_ramp1_error1'
number_of_generators = 3
selected_generators = []        # e.g. ['G5', 'G6']; empty means use the ranking
combine_generators = False      # True overlays the selected generators on one axis
plot_energy_prices = True
plot_feasible_region = True     # RTS ten-minute example at 16:55
folder = Path(__file__).resolve().parent / 'output' / run_name
plot_folder = folder / 'plots'
plot_folder.mkdir(parents=True, exist_ok=True)


# Read the saved rolling results.
dispatch = pd.read_csv(folder / 'dispatch.csv')
summary = pd.read_csv(folder / 'summary.csv').set_index('method')
settings = summary.iloc[0]
dt = settings['dt_hours']
start_hour = settings['start_hour']
end_hour = start_hour + settings['planned_intervals'] * dt
methods = ['miso', 'proposed', 'laed']
labels = [f"MISO {int(settings['look_ahead_minutes'])}-min Product",
          'Enhanced Product', 'Adaptive Robust LAED']
colors = ['#0072B2', '#D55E00', '#009E73']
styles = ['-', '--', ':']
case_label = {'miso': 'MISO ten-generator case', 'rts': 'RTS-GMLC'}[settings['case']]
description = (f"{case_label} | {int(settings['look_ahead_minutes'])}-min look-ahead"
               f" | ramps ×{settings['ramp_factor']:g}")
incomplete = summary[summary['completed_intervals'] < summary['planned_intervals']]
note = '; '.join(f"{row.Index}: {row.completed_intervals}/{row.planned_intervals} intervals"
                 for row in incomplete.itertuples())
plt.rcParams.update({'font.size': 11, 'axes.spines.top': False, 'axes.spines.right': False})


# Rank generators by their largest pairwise dispatch gap, in MW.
# Compare only intervals solved by all three methods; missing output stays missing.
wide = dispatch.pivot(index=['hour', 'unit'], columns='method', values='output_mw')
common = wide.reindex(columns=methods).dropna()
ranking = pd.DataFrame({
    'max_gap_mw': (common.max(axis=1) - common.min(axis=1)).groupby('unit').max(),
    'miso_vs_proposed_mw': (common['miso'] - common['proposed']).abs().groupby('unit').max(),
    'miso_vs_laed_mw': (common['miso'] - common['laed']).abs().groupby('unit').max(),
    'proposed_vs_laed_mw': (common['proposed'] - common['laed']).abs().groupby('unit').max(),
    'compared_intervals': common.groupby('unit').size(),
}).sort_values('max_gap_mw', ascending=False)
ranking.to_csv(plot_folder / 'generator_ranking.csv')
generators = selected_generators or ranking.head(number_of_generators).index.tolist()
print('Generator ranking: maximum dispatch differences in MW')
print(ranking.round(3).to_string())


# Plot separately or overlay the selected generators, always over the full period.
groups = [generators] if combine_generators else [[unit] for unit in generators]
for units in groups:
    fig, ax = plt.subplots(figsize=(10, 4.5))
    for j, (method, label, color, style) in enumerate(zip(methods, labels, colors, styles)):
        for i, unit in enumerate(units):
            rows = dispatch[(dispatch['unit'] == unit) & (dispatch['method'] == method)].sort_values('hour')
            if rows.empty:
                continue
            # Hold each five-minute dispatch through the end of its interval.
            hours = np.r_[rows['hour'], rows['hour'].iloc[-1] + dt]
            output = np.r_[rows['output_mw'], rows['output_mw'].iloc[-1]]
            line_color = plt.get_cmap('tab10')((3 * i + j) % 10) if combine_generators else color
            line_label = f'{unit}: {label}' if combine_generators else label
            ax.step(hours, output, where='post', label=line_label, color=line_color,
                    linestyle=style, linewidth=1.8)
    ax.set(xlabel='Hour of day', ylabel='Dispatch (MW)', xlim=(start_hour, end_hour))
    if not combine_generators:
        ax.set_title(f'{units[0]} — {description}')
    ax.set_ylim(bottom=0)
    ax.set_xticks(np.arange(start_hour, end_hour + 0.001, 3 if end_hour - start_hour > 12 else 1))
    ax.grid(axis='y', alpha=0.2)
    ax.legend(loc='upper center', bbox_to_anchor=(0.5, -0.19), ncol=3, frameon=False,
              fontsize=8 if combine_generators else 9)
    fig.tight_layout(rect=(0, 0.04 if note else 0, 1, 1))
    if note:
        fig.text(0.5, 0.015, f'Incomplete run: {note}. Curves stop at the last solved interval.',
                 ha='center', fontsize=9)
    filename = 'dispatch_combined' if combine_generators else f'dispatch_{units[0]}'
    fig.savefig(plot_folder / f'{filename}.png', dpi=200)
    fig.savefig(plot_folder / f'{filename}.pdf')
    plt.close(fig)


# Energy prices are identical across generators in these single-bus models.
if plot_energy_prices:
    fig, ax = plt.subplots(figsize=(10, 4.5))
    for method, label, color, style in zip(methods, labels, colors, styles):
        rows = dispatch[dispatch['method'] == method].drop_duplicates('hour').sort_values('hour')
        if rows.empty:
            continue
        hours = np.r_[rows['hour'], rows['hour'].iloc[-1] + dt]
        prices = np.r_[rows['energy_price_per_mwh'], rows['energy_price_per_mwh'].iloc[-1]]
        ax.step(hours, prices, where='post', label=label, color=color, linestyle=style, linewidth=1.8)
    ax.set(title=f'Energy prices — {description}', xlabel='Hour of day', ylabel='Energy price ($/MWh)',
           xlim=(start_hour, end_hour))
    ax.set_xticks(np.arange(start_hour, end_hour + 0.001, 3 if end_hour - start_hour > 12 else 1))
    ax.grid(axis='y', alpha=0.2)
    ax.legend(loc='upper center', bbox_to_anchor=(0.5, -0.19), ncol=3, frameon=False, fontsize=9)
    fig.tight_layout(rect=(0, 0.04 if note else 0, 1, 1))
    if note:
        fig.text(0.5, 0.015, f'Incomplete run: {note}. Curves stop at the last solved interval.',
                 ha='center', fontsize=9)
    fig.savefig(plot_folder / 'energy_prices.png', dpi=200)
    fig.savefig(plot_folder / 'energy_prices.pdf')
    plt.close(fig)


# RTS feasible slice and actual decisions, all from the same inherited output.
if plot_feasible_region and settings['case'] == 'rts' and settings['look_ahead_minutes'] == 10:
    import json
    import gurobipy as gp
    from scipy.spatial import ConvexHull
    from matplotlib.lines import Line2D
    from matplotlib.legend_handler import HandlerTuple
    from dispatch import miso_dispatch, proposed_dispatch, laed_dispatch

    hour = 16 + 55 / 60
    units = ['223_STEAM_3', '216_STEAM_1']
    inputs = json.loads((folder / 'inputs.json').read_text())
    names = inputs['names']
    ids = [names.index(unit) for unit in units]
    forecasts = pd.read_csv(folder / 'forecasts.csv')
    window = forecasts[np.isclose(forecasts['hour'], hour)].sort_values('lead_minutes')
    forecast = window['net_load_forecast_mw'].to_numpy()
    error = window['uncertainty_half_width_mw'].to_numpy()[1:]
    previous = dispatch[(dispatch['method'] == 'proposed') & np.isclose(dispatch['hour'], hour - dt)]
    previous = previous.set_index('unit').loc[names, 'output_mw'].to_numpy()
    parameters = [inputs[key] for key in ['p_min', 'p_max', 'ramp_up', 'ramp_down', 'cost_lines']]
    weights = np.random.default_rng(20261130).uniform(.5, 1.5, len(names))

    # First solve each economic objective, using the simulator's tie-break.
    models, decisions = [], []
    for build in [miso_dispatch, proposed_dispatch, laed_dispatch]:
        model, P, *_ = build(*parameters, previous, forecast, error, dt)
        model.optimize()
        assert model.Status == gp.GRB.OPTIMAL
        lock = model.addConstr(model.getObjective() == model.ObjVal)
        model.setObjective(gp.quicksum(weights[g] * P[g] for g in range(len(names))))
        model.optimize()
        assert model.Status == gp.GRB.OPTIMAL
        decisions.append(np.array([P[g].X for g in range(len(names))]))
        model.remove(lock)       # The feasible region must not retain a cost restriction.
        models.append((model, P))

    # A two-dimensional affine slice through the three complete dispatches.
    # Other generators follow this plane; future outputs remain free.
    base = decisions[1]
    differences = np.column_stack([decisions[0] - base, decisions[2] - base])
    if np.max(np.abs(differences[:, 0])) < 1e-7:
        # Coincident product decisions: use a transfer between the two units.
        differences[:, 0] = 0
        differences[ids, 0] = [1, -1]
    plane = differences @ np.linalg.inv(differences[ids])
    polygons, vertex_rows = [], []
    for method, (model, P) in zip(methods, models):
        for g in range(len(names)):
            if g not in ids:
                model.addConstr(P[g] == base[g] + gp.quicksum(
                    plane[g, j] * (P[ids[j]] - base[ids[j]]) for j in range(2)))

        # Maximize in four directions, then check each polygon edge for missing points.
        points = np.empty((0, 2))
        directions = np.array([[1, 0], [0, 1], [-1, 0], [0, -1]])
        bounds = np.full(4, -np.inf)
        while True:
            candidates = []
            for direction in directions:
                model.setObjective(gp.quicksum(direction[j] * P[ids[j]] for j in range(2)), gp.GRB.MAXIMIZE)
                model.optimize()
                assert model.Status == gp.GRB.OPTIMAL
                candidates.append([P[g].X for g in ids])
            candidates = np.array(candidates)
            if np.all(np.sum(directions * candidates, axis=1) <= bounds + 2e-7):
                break
            points = np.unique(np.round(np.vstack([points, candidates]), 9), axis=0)
            hull = ConvexHull(points)
            vertices = points[hull.vertices]
            directions, bounds = hull.equations[:, :2], -hull.equations[:, 2]
        polygons.append(vertices)
        vertex_rows.extend({'method': method, units[0]: x, units[1]: y} for x, y in vertices)
        model.dispose()

    region_colors = ['#C4651A', '#0072B2', '#76409C']
    region_styles = ['--', '-', ':']
    region_labels = ['10-minute MISO product', 'Proposed product', 'Causal robust LAED']
    markers = ['s', 'o', '^']
    fig, ax = plt.subplots(figsize=(6.5, 3.6))
    fig.subplots_adjust(left=.12, right=.97, bottom=.18, top=.80)
    lines, symbols = [], []
    for j in range(3):
        polygon = np.vstack([polygons[j], polygons[j][0]])
        line, = ax.plot(*polygon.T, color=region_colors[j], linestyle=region_styles[j],
                        linewidth=3.3 if j == 1 else 1.8, label=region_labels[j])
        ax.plot(*decisions[j][ids], marker=markers[j], color=region_colors[j],
                markerfacecolor='white', markeredgewidth=2.4, markersize=12, zorder=5)
        lines.append(line)
        symbols.append(Line2D([], [], color=region_colors[j], linestyle='none',
                              marker=markers[j], markerfacecolor='white',
                              markeredgewidth=1.6, markersize=8))
    ax.set(xlabel=f'{units[0]} current output (MW)', ylabel=f'{units[1]} current output (MW)')
    ax.margins(.1)
    ax.grid(color='#E5E8EA', linewidth=.65)
    ax.set_axisbelow(True)
    fig.legend(handles=lines, loc='upper center', bbox_to_anchor=(.53, .99), ncol=3,
               frameon=False, fontsize=8.5)
    fig.legend([tuple(symbols)], ['Current dispatch decisions'],
               handler_map={tuple: HandlerTuple(ndivide=None, pad=.7)},
               loc='upper center', bbox_to_anchor=(.53, .90), frameon=False, fontsize=8.5, handlelength=4.3)
    fig.savefig(plot_folder / 'feasible_region.png', dpi=200)
    fig.savefig(plot_folder / 'feasible_region.pdf')
    plt.close(fig)
    pd.DataFrame(vertex_rows).to_csv(plot_folder / 'feasible_region_vertices.csv', index=False)
    pd.DataFrame(decisions, index=methods, columns=names).rename_axis('method').to_csv(
        plot_folder / 'feasible_region_dispatch.csv')


# LOC results are optional: run simulate_loc.py first to include this figure.
if (folder / 'loc/loc_summary.csv').exists():
    loc = pd.read_csv(folder / 'loc/loc_summary.csv')
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.5))
    for i, (method, label, color) in enumerate(zip(methods, labels, colors)):
        rows = loc[loc['method'] == method].sort_values('price_error_percent')
        axes[0].bar(i, rows['ex_post_loc'].iloc[0], color=color)
        axes[1].plot(rows['price_error_percent'], rows['ex_ante_loc_estimate'],
                     marker='o', label=label, color=color)
    axes[0].set(title='Ex-post LOC', ylabel='Profit opportunity ($)',
                xticks=range(3), xticklabels=['MISO-style', 'Proposed', 'Robust LAED'])
    axes[1].set(title='Ex-ante LOC estimate: ten-minute policy',
                xlabel='Price forecast error setting (%)', ylabel='Mean realized profit gain ($)')
    axes[1].axhline(0, color='0.5', linewidth=0.8)
    axes[1].legend(frameon=False, fontsize=8)
    for ax in axes:
        ax.grid(axis='y', alpha=0.2)
        ax.set_axisbelow(True)
    periods = int(loc['evaluated_intervals'].iloc[0])
    fig.suptitle(f'{case_label} | {periods * dt:g} hours evaluated | {int(settings["look_ahead_minutes"])}-min market window')
    fig.tight_layout(rect=(0, 0.09, 1, 1))
    fig.text(0.5, 0.025, 'Ex ante: mean gain of the specified rolling strategy; losses retained. Ex post: full-period hindsight.',
             ha='center', fontsize=9)
    fig.savefig(plot_folder / 'loc_comparison.png', dpi=200)
    fig.savefig(plot_folder / 'loc_comparison.pdf')
    plt.close(fig)

print(f'Saved plots and generator ranking to {plot_folder}')
