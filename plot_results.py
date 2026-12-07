"""Render the report's four figures and two tables from saved result data."""
import json
import os
from pathlib import Path
import tempfile

# Keep caches out of the reproducibility package.
os.environ.setdefault('MPLCONFIGDIR', str(Path(tempfile.gettempdir()) / 'ramp_dispatch_matplotlib'))
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / 'results'
FIGURES = RESULTS / 'figures'
METHODS = ['miso', 'proposed', 'laed']
UNITS = ['223_STEAM_3', '216_STEAM_1']
LABELS = ['MISO 10-min Product', 'Proposed Product', 'Adaptive Robust LAED']
STYLES = ['-', '--', ':']


def save(fig, name):
    fig.savefig(FIGURES / f'{name}.pdf', facecolor='white')
    fig.savefig(FIGURES / f'{name}.png', dpi=180, facecolor='white')
    plt.close(fig)


def feasible_region():
    vertices = pd.read_csv(RESULTS / 'feasible_region_vertices.csv')
    decisions = pd.read_csv(RESULTS / 'feasible_region_dispatch.csv').set_index('method')
    fig, ax = plt.subplots(figsize=(6.5, 3.6))
    fig.subplots_adjust(left=.12, right=.97, bottom=.18, top=.80)
    colors, styles, markers = ['#C4651A', '#0072B2', '#76409C'], ['--', '-', ':'], ['s', 'o', '^']
    for j, method in enumerate(METHODS):
        xy = vertices[vertices.method.eq(method)][UNITS].to_numpy()
        xy = np.vstack([xy, xy[0]])
        ax.plot(*xy.T, color=colors[j], linestyle=styles[j], linewidth=3.3 if j == 1 else 1.8,
                label=['10-minute MISO product', 'Proposed product', 'Causal robust LAED'][j])
        ax.plot(*decisions.loc[method, UNITS].to_numpy(), marker=markers[j], color=colors[j],
                markerfacecolor='white', markeredgewidth=2.4, markersize=12, zorder=5)
    ax.set(xlabel=f'{UNITS[0]} current output (MW)', ylabel=f'{UNITS[1]} current output (MW)')
    ax.margins(.1)
    ax.grid(color='#E5E8EA', linewidth=.65)
    ax.set_axisbelow(True)
    fig.legend(loc='upper center', bbox_to_anchor=(.53, .99), ncol=3, frameon=False, fontsize=8.5)
    fig.text(.53, .83, 'Markers: current dispatch decisions', ha='center', fontsize=8.5)
    save(fig, 'feasible_region')


def rolling_dispatch():
    data = pd.read_csv(RESULTS / 'rts_10min_ramp0.95_error2/dispatch.csv')
    fig, ax = plt.subplots(figsize=(10, 4.5))
    for j, method in enumerate(METHODS):
        for i, unit in enumerate(UNITS):
            rows = data[data.method.eq(method) & data.unit.eq(unit)].sort_values('hour')
            ax.step(np.r_[rows.hour, 21], np.r_[rows.output_mw, rows.output_mw.iloc[-1]],
                    where='post', label=f'{unit}: {LABELS[j]}', color=plt.get_cmap('tab10')(3 * i + j),
                    linestyle=STYLES[j], linewidth=1.8)
    ax.set(xlabel='Hour of day', ylabel='Dispatch (MW)', xlim=(15, 21), ylim=(0, None))
    ax.set_xticks(np.arange(15, 22))
    ax.grid(axis='y', alpha=.2)
    ax.legend(loc='upper center', bbox_to_anchor=(.5, -.19), ncol=3, frameon=False, fontsize=8)
    fig.tight_layout()
    save(fig, 'dispatch_combined')


def horizon_prices():
    data = pd.read_csv(RESULTS / 'horizon_price_differences.csv')
    fig, ax = plt.subplots(figsize=(9, 3.9))
    for horizon, color in zip([10, 20, 30], ['#0072b2', '#d55e00', '#009e73']):
        rows = data[data.horizon_minutes.eq(horizon)].sort_values('hour')
        ax.step(np.r_[rows.hour, 21], np.r_[rows.price_difference_per_mwh, rows.price_difference_per_mwh.iloc[-1]],
                where='post', color=color, linewidth=1.8, label=f'LAED - Proposed, {horizon} min')
    ax.set(xlim=(15, 21), xlabel='Hour of day', ylabel='Energy price difference ($/MWh)')
    ax.set_xticks(np.arange(15, 22))
    ax.grid(axis='y', color='#dddddf', linewidth=.7)
    ax.set_axisbelow(True)
    fig.legend(loc='upper center', bbox_to_anchor=(.55, 1.01), ncol=3, frameon=False, fontsize=9.5)
    fig.subplots_adjust(left=.105, right=.985, bottom=.16, top=.86)
    save(fig, 'rts_horizon_price_differences')


def reversal():
    data = json.loads((RESULTS / 'reversal_data.json').read_text())
    lo, hi, initial, ramp = [data[k] for k in ['minimum_MW', 'maximum_MW', 'initial_output_MW', 'ramp_limit_MW_per_interval']]
    with plt.rc_context({'font.family': 'DejaVu Serif', 'font.size': 8.5, 'mathtext.fontset': 'dejavuserif'}):
        fig, axes = plt.subplots(1, 2, figsize=(7.1, 2.6), sharey=True)
        fig.subplots_adjust(left=.065, right=.985, bottom=.14, top=.72, wspace=.22)
        fig.text(.5, .975, rf'$0\leq p_1\leq{hi:g}$ MW; $p_1(t)={initial:g}$ MW; $R_1^\pm={ramp:g}$ MW/interval',
                 ha='center', va='top', fontsize=8.5)
        fig.legend(handles=[Patch(facecolor='0.92', edgecolor='0.55', label='Physical capability'),
            Line2D([], [], color='0.12', marker='o', label='Demand'),
            Line2D([], [], color='#37699a', linestyle='--', label='Conventional RP'),
            Line2D([], [], color='#ad7034', linestyle='--', label='Zhang enhanced RP')],
            loc='upper center', bbox_to_anchor=(.51, .90), ncol=4, frameon=False,
            fontsize=7.5, handlelength=1.4, columnspacing=1.2)
        for k, (ax, case) in enumerate(zip(axes, data['cases'])):
            demand = case['demand_MW']
            for tau in [0, 1]:
                fraction = np.linspace(0, 1, 101)
                lower = np.maximum(lo, demand[tau] - ramp * fraction)
                upper = np.minimum(hi, demand[tau] + ramp * fraction)
                ax.fill_between(tau + fraction, lower, upper, color='0.92')
                ax.plot(tau + fraction, lower, color='0.55', lw=.8)
                ax.plot(tau + fraction, upper, color='0.55', lw=.8)
                ax.plot([tau + 1] * 2, [lower[-1], upper[-1]], color='0.55', lw=.6)
            # A visual explanation of the solved Zhang classification, not a ramp limit.
            zhang_upper = demand[1] + min(ramp, hi - initial)
            ax.plot([1, 2], [demand[1], zhang_upper], color='#ad7034', ls='--', lw=1.4)
            ax.plot([0, 1, 2], demand, color='0.12', marker='o', ms=3.5, lw=1.7)
            ax.plot([0, 2], [demand[0], demand[-1]], color='#37699a', ls='--', lw=1.4)
            ax.scatter([2], [demand[-1]], marker='D', s=60, facecolors='none', edgecolors='#37699a', zorder=8)
            bottom = zhang_upper if k == 0 else min(hi, demand[1] + ramp)
            ax.annotate('', xy=(2.1, demand[-1]), xytext=(2.1, bottom),
                        arrowprops={'arrowstyle': '<->', 'color': '0.25', 'lw': .8})
            label = 'false\nrejection' if k == 0 else 'shortfall'
            ax.text(2.17, (demand[-1] + bottom) / 2, f'{demand[-1] - bottom:g} MW\n{label}',
                    fontsize=7.5, ha='left', va='center')
            title = 'Physically feasible' if case['laed'] else 'Physically infeasible'
            path = r'$' + r'\to'.join(f'{x:g}' for x in demand) + '$'
            ax.set_title(f'({chr(97 + k)}) {title}: {path}', fontsize=8.7, loc='left', pad=7)
            ax.set_xticks([0, 1, 2], [r'$t$', r'$t+1$', r'$t+2$'])
            ax.set_yticks(range(6))
            ax.set(xlim=(-.10, 2.68), ylim=(-.12, 5.22))
            ax.grid(axis='y', color='0.88', lw=.4)
            ax.set_axisbelow(True)
        axes[0].set_ylabel('Output / demand (MW)', fontsize=8.4)
        save(fig, 'reversal_demonstration')


def tables():
    toy = pd.read_csv(RESULTS / 'table_1_reversals.csv')
    lines = [r'\begin{tabular}{lcccc}', r'\hline',
             r'Demand (MW) & Standard RP & Zhang et al. & Proposed & LAED \\', r'\hline']
    for _, row in toy.iterrows():
        demand = '$' + row['demand'].replace(' -> ', r'\to') + '$'
        lines.append(' & '.join([demand] + ['Feasible' if row[m] else 'Infeasible'
                                          for m in ['standard', 'zhang', 'proposed', 'laed']]) + r' \\')
    lines += [r'\hline', r'\end{tabular}']
    (RESULTS / 'table_1_reversals.tex').write_text('\n'.join(lines) + '\n')
    loc = pd.read_csv(RESULTS / 'table_2_loc.csv')
    lines = [r'\begin{tabular}{ccrrr}', r'\hline',
             r'Ramp multiplier & Uncertainty (\%) & MISO & Proposed & LAED \\', r'\hline']
    for _, row in loc.iterrows():
        values = [round(row[m], 2) for m in METHODS]
        cells = [rf'\textbf{{{v:.2f}}}' if v == min(values) else f'{v:.2f}' for v in values]
        lines.append(' & '.join([f'{row.ramp_multiplier:.2f}', f'{row.uncertainty_percent:.1f}'] + cells) + r' \\')
    lines += [r'\hline', r'\end{tabular}']
    (RESULTS / 'table_2_loc.tex').write_text('\n'.join(lines) + '\n')


def main():
    FIGURES.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({'font.family': 'DejaVu Sans', 'font.size': 11, 'pdf.fonttype': 42,
                         'axes.spines.top': False, 'axes.spines.right': False})
    feasible_region()
    rolling_dispatch()
    horizon_prices()
    reversal()
    tables()
    print(f'Saved four report figures and two tables in {RESULTS}', flush=True)


if __name__ == '__main__':
    main()
