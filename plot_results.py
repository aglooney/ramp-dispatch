"""Read saved CSVs and make plots. Run: python plot_results.py"""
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
plot_energy_prices = True
folder = Path(__file__).resolve().parent / 'output' / run_name
plot_folder = folder / 'plots'
plot_folder.mkdir(parents=True, exist_ok=True)


# Read results. This script does not import or rerun the simulator.
dispatch = pd.read_csv(folder / 'dispatch.csv')
summary = pd.read_csv(folder / 'summary.csv').set_index('method')
settings = summary.iloc[0]
dt = settings['dt_hours']
start_hour = settings['start_hour']
end_hour = start_hour + settings['planned_intervals'] * dt
methods = ['miso', 'proposed', 'laed']
labels = [f"MISO-style {int(settings['look_ahead_minutes'])}-min product",
          'Proposed product', 'Adaptive robust LAED']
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


# One generator per figure, all three methods, over the full simulation period.
for unit in generators:
    fig, ax = plt.subplots(figsize=(10, 4.5))
    for method, label, color, style in zip(methods, labels, colors, styles):
        rows = dispatch[(dispatch['unit'] == unit) & (dispatch['method'] == method)].sort_values('hour')
        if rows.empty:
            continue
        # Hold each five-minute dispatch through the end of its interval.
        hours = np.r_[rows['hour'], rows['hour'].iloc[-1] + dt]
        output = np.r_[rows['output_mw'], rows['output_mw'].iloc[-1]]
        ax.step(hours, output, where='post', label=label, color=color, linestyle=style, linewidth=1.8)
    ax.set(title=f'{unit} — {description}', xlabel='Hour of day', ylabel='Dispatch (MW)',
           xlim=(start_hour, end_hour))
    ax.set_ylim(bottom=0)
    ax.set_xticks(np.arange(start_hour, end_hour + 0.001, 3 if end_hour - start_hour > 12 else 1))
    ax.grid(axis='y', alpha=0.2)
    ax.legend(loc='upper center', bbox_to_anchor=(0.5, -0.19), ncol=3, frameon=False, fontsize=9)
    fig.tight_layout(rect=(0, 0.04 if note else 0, 1, 1))
    if note:
        fig.text(0.5, 0.015, f'Incomplete run: {note}. Curves stop at the last solved interval.',
                 ha='center', fontsize=9)
    fig.savefig(plot_folder / f'dispatch_{unit}.png', dpi=200)
    fig.savefig(plot_folder / f'dispatch_{unit}.pdf')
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
