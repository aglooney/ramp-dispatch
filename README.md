# Ramp dispatch

Five Python files for the current dispatch experiments:

- `simulate.py`: settings, system data, rolling simulation, and CSV output.
- `dispatch.py`: explicit MISO-style, proposed-product, and adaptive robust LAED models.
- `pricing.py`: energy/product dual prices and generator payments.
- `plot_results.py`: saved-run plots and an optional solved RTS feasible-region plot.
- `simulate_loc.py`: ex-post LOC and a rolling ten-minute ex-ante LOC estimate.

Edit the settings at the top of `simulate.py`, then run:

```sh
python -m pip install -r requirements.txt
python simulate.py
python plot_results.py
```

Requires Python 3.10+ and a working Gurobi license. The default is the original
ten-generator MISO case over 24 hours with a 10-minute look-ahead. Set `case = 'rts'`
for the six-hour RTS-GMLC snapshot with 17 online thermal units. Both use fixed
commitment and omit transmission. Input provenance is in `data/SOURCES.md`.

`ramp_factor` multiplies both ramp directions. At every clearing,
`uncertainty_percent` sets the +10-minute net-load uncertainty half-width as a
percentage of that clearing's +10-minute net-load forecast. Other leads scale
by `sqrt(tau / 2)`, so the +5-minute bound is the +10-minute bound divided by
`sqrt(2)`. The reference changes as the window rolls and remains the +10-minute
forecast when the dispatch horizon is extended. These are protection bounds,
not sampled forecast errors. Set the percentage to zero for deterministic forecasts.
The RTS data include up to 60 minutes of forecast tail, but the robust tree
grows exponentially; start with 10, 20, or 30 minutes. Larger trees require a
Gurobi license without the restricted model-size limit.

The MISO-style comparator buys one upward product at the horizon endpoint.
The proposed formulation includes both directional endpoints at every future
interval, plus adjacent-transition and range requirements. Both minimize current
production cost. LAED minimizes current plus worst-case cumulative future cost
on a causal scenario tree. `current_cost_only=True` in `laed_dispatch` removes
future costs for the feasibility comparison. The established equivalence result
is for two future intervals under the project's assumptions; no general claim
is made for longer windows. The notebook supplied the code's layout, while these
formulations remain those used in the current studies.

Each dispatch function returns the model, current output variables, energy
balance, product constraints, and credited product quantities. `load` includes
the current interval and H future forecasts; `error` contains H half-widths.
Ramps are MW per interval. `cost_lines[g]` defines the hourly cost as
`max(slope * MW + intercept)`; the model multiplies it by `dt` in hours.

Prices come from the economic objective before the common dispatch tie-break.
Energy prices are $/MWh; product prices are $/MW for that clearing, already time-scaled.
Energy payments are `dt * price * output`; product payments are `price * awarded_MW`.
The energy dual holds product requirements fixed. Degenerate LP prices need not
be unique. LAED receives energy-only payments here.

Results go to four CSVs in the run's folder under `output/`:

- `dispatch.csv`: output, energy price, payments, costs, and profit per generator and interval.
- `product_prices.csv`: product prices and requirements per interval.
- `summary.csv`: run settings, completed intervals, solver status, and totals over solved intervals.
- `forecasts.csv`: forecast net load and uncertainty half-width at every clearing and lead.

If a clearing does not solve optimally, that method stops and prints the interval
and solver status. There is no load-shedding variable or fallback dispatch.
Partial-run totals are not full-period comparisons.
`inputs.json` saves the exact fleet, costs, ramp limits, and initial outputs for LOC.

In `plot_results.py`, set `run_name` to the output folder to plot. The default
plots the three generators with the largest maximum pairwise dispatch differences.
Each generator gets its own full-period figure with all three dispatch methods.
Set `selected_generators = ['G5', 'G6']` to choose units yourself, or change
`number_of_generators`. An energy-price comparison is also saved; set
`plot_energy_prices = False` to skip it.

To overlay the two RTS generators on one axis with six legend entries, set
`run_name = 'rts_10min_ramp1_error1'`,
`selected_generators = ['223_STEAM_3', '216_STEAM_1']`, and
`combine_generators = True`. This saves `dispatch_combined.png` and `.pdf`.
Colors distinguish the six lines; line styles distinguish the dispatch methods.
Set `plot_energy_prices = False` to generate just the two report figures when
no LOC results are present.

Plots are saved as PNG and PDF in the run's `plots/` folder. `generator_ranking.csv`
lists the maximum differences for each pair of methods. Rankings use only
intervals solved by all three methods; incomplete curves stop where dispatch
stopped. Rerun `simulate.py` once to add `summary.csv` to an older run.

For the RTS feasible-region figure, run the simulator with `case = 'rts'`,
`look_ahead_minutes = 10`, `ramp_factor = 1.0`, and `uncertainty_percent = 1.0`.
Then set `run_name = 'rts_10min_ramp1_error1'` in `plot_results.py` and run it.
The `plot_feasible_region` block reuses the three dispatch functions at 16:55,
all starting from the proposed-product output at 16:50, with the forecast and
bounds saved in `forecasts.csv`. It plots an affine slice
through their three full current dispatches, with actual decisions marked by
symbols. When the two product decisions coincide, the second plane direction
transfers output between the displayed generators while holding the others fixed.
At the 1% baseline, the MISO and proposed decisions coincide, so their square
and circle overlap.
Other generators follow that plane; this is not a free projection onto
two units. The boundary search checks every polygon edge to a 2e-7 MW tolerance.
It needs Gurobi and SciPy, and saves `feasible_region.png`, `.pdf`, and two backing
CSVs in the run's `plots/` folder. The chosen hour and generators are for this
specific example; a different case may need different generators or slice
directions. Set `plot_feasible_region = False` for saved-CSV plots only.

To calculate LOC, first run `simulate.py` for the desired cases, then edit
`run_names` at the top of `simulate_loc.py` and run `python simulate_loc.py`.
The default uses both ten-minute cases, price-error settings of 0% and 20%, and
four noisy-forecast replications. Add 5, 10, or 40 to `price_error_percents` to
extend the sensitivity. Older runs need one simulator rerun to save `inputs.json`.

Ex-post LOC is the best whole-period hindsight profit minus dispatch-following
profit. The ex-ante estimate is the mean realized profit gain of a fixed rolling
strategy: observe current prices and dispatch instruction, optimize current/+5/+10
minutes, implement only the first output, and replan from the supplier's own
output. The terminal value is zero. Near the end, use only remaining intervals.
Both respect capacities and directional ramps and recalculate energy and all
retained product payments at the candidate output. Prices remain fixed under
deviation; suppliers have no system load-balance constraint.

Future primitive-price errors have standard deviation equal to the chosen
percentage times `max(abs(price), $10/MWh equivalent)` at +10 minutes; divide
by sqrt(2) at +5 minutes. Current prices are exact. Following the existing LOC
experiments, the primitive energy price subtracts upward endpoint prices and
adds downward endpoint prices. Perturb that component and retained product-price
components, floor forecast product prices at zero, then reconstruct energy prices.
The percentage therefore applies to the primitive components. Shocks have 0.7
persistence across forecast origins and are paired across methods/error settings.

The ex-ante figure is a tested strategy's signed gain, not the exact optimum
over all adaptive policies. Negative outcomes are retained; there is no hindsight
choice between following dispatch and deviating. The 0% setting is a ten-minute
perfect-price control, not full-period ex-post LOC. These calculations use the
current saved market paths, without adding random net-load forecast errors.
They reuse the earlier incentive definitions, not the older experiments' market
paths or results. The supplier's window stays at ten minutes even if the chosen
market run uses a longer window.

Each run's `loc/` folder contains generator results, replication totals, mean
results, supplier trajectories, and forecast settings. Incomplete market runs
use only the prefix solved by all three methods; CSVs record its length. Run
`plot_results.py` again to add `plots/loc_comparison.png` and `.pdf`.
Rerun the LOC calculation whenever you change the underlying dispatch run.

AI assistance was used to prepare and check this implementation.
