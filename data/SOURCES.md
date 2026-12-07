# RTS-GMLC input used by the final report

`rts_case.json` is a derived input from RTS-GMLC revision
`3ece0d3725c844056132393ee252b3083dd4eab4`:
https://github.com/GridMod/RTS-GMLC/tree/3ece0d3725c844056132393ee252b3083dd4eab4

Credit: DOE/NREL/Alliance for Sustainable Energy and the RTS-GMLC contributors.
The required data notice is retained in `RTS_NOTICE.txt`.

The snapshot fixes 17 online thermal units from the preliminary commitment for
January 9, 2020. It contains generator minimum/maximum output, convex cost
segments, directional ramp limits, initial output, and the 15:00-21:00 net-load
profile plus forecast tail. The report takes this commitment and initial state
as inputs; this package does not rerun unit commitment.

Net load is aggregate load across the three areas minus wind, PV, rooftop PV,
and hydro. The report applies no load or capacity scaling. Ramp multipliers and
uncertainty widths are applied by `reproduce.py`, with forecast centers equal to
the saved realized profile and no sampled demand errors.

Source paths under the revision above:
- `RTS_Data/SourceData/gen.csv`
- `RTS_Data/timeseries_data_files/Load/REAL_TIME_regional_Load.csv`
- `RTS_Data/timeseries_data_files/WIND/REAL_TIME_wind.csv`
- `RTS_Data/timeseries_data_files/PV/REAL_TIME_pv.csv`
- `RTS_Data/timeseries_data_files/RTPV/REAL_TIME_rtpv.csv`
- `RTS_Data/timeseries_data_files/Hydro/REAL_TIME_hydro.csv`

The two one-generator toy trajectories are specified directly in `reproduce.py`:
0-4.5 MW capacity, 2 MW/interval ramps, initial output 3 MW, demands 3-2-4 and
3-1-4 MW. They are deliberately constructed feasibility counterexamples.
