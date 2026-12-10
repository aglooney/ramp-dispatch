# Final-report reproducibility package

Reproduces the five figures and three tables retained in the 15.S09 final report
on ramp products and look-ahead dispatch. All optimization models are built in
**Pyomo** and solved by the **Gurobi Optimizer command-line executable**. The
package neither imports nor requires `gurobipy`.

## Run

Install Python 3.11+ and the full Gurobi Optimizer distribution with a valid
license. Ensure `gurobi_cl --version` works. Installing a Python solver package
alone is insufficient. The checked environment uses Pyomo 6.10.1 and Gurobi
Optimizer 13.0.1; exact dual prices can depend on solver version and presolve.

From this directory:

```sh
python -m pip install -r requirements.txt
python reproduce.py
```

This solves the report experiments and writes every figure, table, and its
backing data under `results/`. Generated results are ignored by Git and are not
distributed with the source. The small fixed input dataset is in `data/`.
After the first run, figures and tables can be redrawn without a solver:

```sh
python plot_results.py
```

To reproduce only the horizon-sensitivity pricing plot:

```sh
python reproduce.py --only horizons
```

This solves Enhanced Product and LAED for **5, 15, 30, 45, and 60 minutes**, with
ramps x0.85 and zero uncertainty, using the saved RTS net-load profile. It writes
`results/horizon_price_differences.csv`, each horizon's dispatch and settings,
and `results/figures/rts_horizon_price_differences.pdf` plus a PNG preview.
No other experiment outputs are needed. To redraw only this plot from its CSV:

```sh
python plot_results.py --only horizons
```

Other partial reruns are `python reproduce.py --only toy`, `--only baseline`,
`--only loc`, and `--only timing`. `--only loc` includes the baseline feasible slice. These
partial runs update data; run `plot_results.py` after all required data are
present. Run `python reproduce.py` to generate the complete results locally.

## Report mapping

| Report exhibit | Settings and backing data | Generated artifact |
|---|---|---|
| Figure 1: reversal demonstration | Same Pyomo-solved toy as Table 1; `reversal_data.json` | `figures/reversal_demonstration.pdf` |
| Table 1: reversal feasibility | Two toy trajectories; `table_1_reversals.csv`, `reversal_data.json` | `table_1_reversals.tex` |
| Figure 2: feasible current outputs | 16:55, common inherited output, ramps x0.95, 2% box; `feasible_region_*.csv` and settings JSON | `figures/feasible_region.pdf` |
| Figure 3: rolling dispatch | 72 five-minute clearings, ramps x0.95, 2% box; `rts_10min_ramp0.95_error2/dispatch.csv` | `figures/dispatch_combined.pdf` |
| Figure 4: energy and capability prices | Same run; `rts_10min_ramp0.95_error2/dispatch.csv` and `product_prices.csv` | `figures/rts_prices.pdf` |
| Table 2: six-hour cost and payments | Same run, summed over units and clearings; `table_payments.csv` | `table_payments.tex` |
| Table 3: aggregate ex-post LOC | Seven settings below; each run's dispatch, product prices, and generator LOC; `table_2_loc.csv` | `table_2_loc.tex` |
| Figure 5: horizon sensitivity | Ramps x0.85, zero uncertainty, 5/15/30/45/60 minutes; `horizon_price_differences.csv` and corresponding runs | `figures/rts_horizon_price_differences.pdf` |
| Solver-time paragraph | Baseline, one warm-up per method, five repetitions of 72 clearings; `timing_clearings.csv` | `timing_summary.csv` |
| Longer-horizon feasibility statement | Fix each proposed current dispatch and solve an explicit deterministic LAED feasibility LP | Each horizon's `physical_continuations.csv` |

Table 3 settings `(ramp multiplier, uncertainty percent)` are:
`(0.90, 1)`, `(0.92, 1)`, `(0.92, 2)`, `(0.95, 1)`,
`(0.95, 2)`, `(1.25, 1)`, `(1.25, 3)`.

## Three source files

- `dispatch.py`: Pyomo formulations, Gurobi CLI interface, clearing prices,
  common dispatch tie-break, and the supplier self-scheduling LP.
- `reproduce.py`: the exact report settings, rolling runs, LOC calculations,
  common-state feasible slice, toy classifications, continuation checks, and timing.
- `plot_results.py`: plots and LaTeX tables from saved results.

The optimization formulations are:

1. Standard endpoint ramp product, with both directions in the toy and an
   upward-only MISO-style comparator in the RTS study.
2. Zhang's nested-award growth constraints, used in the toy comparison.
3. The proposed product with directional endpoints, adjacent-transition
   deliverability, and terminal-range requirements for positive uncertainty.
4. LAED with a causal low/high scenario tree. Shared observed histories share
   dispatch decisions. Zero uncertainty produces a deterministic path.
5. A price-taking supplier LP maximizing whole-period profit for ex-post LOC.

The product clearings minimize current production cost. LAED minimizes current
plus worst-case cumulative future cost. Costs use linear epigraphs of convex
piecewise-linear functions. All variables are continuous; minimum credits are
represented by linear upper bounds. Current balance, capacities, inherited
ramps, and future constraints are hard: failed solves stop the experiment, with
no shedding variables or substitute dispatch. All reported comparisons use
complete 72-interval paths.

## Computational conventions

- Inputs: the same saved RTS commitment, fleet, and starting output for every
  method. See `data/SOURCES.md` and the retained RTS data notice.
- Five-minute intervals. The +10-minute box half-width is the stated percentage
  of the +10-minute net-load forecast; other leads scale by `sqrt(tau / 2)`.
  These are protection bounds, not sampled errors or calibrated confidence
  intervals. Realized demand follows the forecast centers.
- Only current dispatch is implemented. Each method then inherits its own
  output. The feasible-region illustration instead shares one inherited state.
- Figure 2 is an affine slice through three full dispatch vectors. The other
  generator outputs follow the saved plane, rather than varying freely.
- Gurobi dual simplex (`Method=1`), one thread, feasibility and optimality
  tolerances `1e-8`. The positive-uncertainty experiments use `DualReductions=1`;
  the deterministic horizon study and toy use `DualReductions=0`. Redundant
  zero-uncertainty range rows are omitted.
- Economic prices are read before locking the primary objective and applying
  the common seeded linear tie-break (NumPy seed 20261130). LP dual prices can
  be nonunique; no uniqueness or monotonic horizon-price trend is claimed.
  If the secondary solve reports infeasibility at the cost lock, the identical
  LP is retried with `Presolve=0` and `FeasibilityTol=1e-7`. This handles numerical
  failures observed in the 45/60-minute cases; model constraints and primary
  prices are unchanged. Retry hours are recorded in each run's settings JSON,
  and returned dispatches must still satisfy the `1e-6` MW physical checks.
- Energy prices are balance duals divided by 5/60, in dollars/MWh, holding
  capability requirements fixed. Capability multipliers are dollars/MW per
  clearing. Actual revenue includes energy and credited capability payments.
- Ex-post LOC is best whole-period self-scheduling profit minus actual profit,
  at fixed market prices and with identical supplier capacity/ramp/initial
  conditions. A deviation may earn the same locally feasible capability
  payments. LAED receives energy-only payments. No ex-ante experiments are run.
- The proven equivalence is for two future intervals. The horizon curves
  compare operational prices and do not test full feasible-region equivalence.
  The enhanced product imposes its endpoint and adjacent-transition constraints
  throughout each horizon. The saved demand tail supplies all 12 future
  intervals even at the final clearing of the 60-minute case.
- The horizon runs also check all 360 proposed current decisions by fixing them
  in an explicit physical LAED model with zero objective. This tests the chosen
  decisions, not equality of the full feasible regions.
- Timing uses five 72-clearing repetitions after one warm-up per method, with
  sequential execution and randomized method order (seed 20261207). Primary
  time is Gurobi's own `Runtime`, including presolve but excluding model building,
  process startup, file transfer, and the secondary tie-break solve. Complete
  clearing time includes those operations. Timings depend on hardware and load;
  the report's 0.31/0.51/1.86 ms are measurements on its Apple M4, not constants
  that a rerun is expected to match exactly.

Each run writes its environment to `results/run_environment.json`. PDF figures,
PNG previews, LaTeX tables, and CSV/JSON backing data are stored under
`results/`. Solver LP/JSON intermediates are temporary.

AI assistance was used to implement, migrate, and check this package.
