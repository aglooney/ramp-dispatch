# Included inputs

`miso_profile.csv` is the recovered `2032_Aug.csv` used in the project's
ten-generator studies. Column `y1` supplies the projected August-2032 daily
net-load shape, not observed operations. Original file SHA-256:
`1c9a6bde8a3dc624db03133149780279c7f20a22e7e0cb42f3d04dcfc35a033e`.
The included copy normalizes line endings to LF; all numerical values are unchanged.
Fleet parameters are those used with the January-2026 PSCC preprint:
https://arxiv.org/abs/2601.22120v1 . The code documents its own interpolation
and mean scaling and does not claim exact replication of the paper's results.

`rts_case.json` is a compact derived input from RTS-GMLC, commit
`3ece0d3725c844056132393ee252b3083dd4eab4`:
https://github.com/GridMod/RTS-GMLC/tree/3ece0d3725c844056132393ee252b3083dd4eab4 .
Credit: DOE/NREL/Alliance for Sustainable Energy and the RTS-GMLC contributors.
The full required data notice is retained in `RTS_NOTICE.txt`.

The snapshot uses the existing January 9, 2020 commitment (17 online thermal
units from 73 available) and source generator limits, ramps, and convex cost
curves. Net load sums all three areas' load minus wind, PV, rooftop PV, and hydro.
It includes 72 implemented five-minute points starting at 15:00 and 12 forecast
tail points. No transmission constraints or load scaling are applied. Rolling
dispatch uses each clearing's ten-minute-ahead net-load forecast as the
uncertainty reference; the snapshot's legacy gross-load reference is not used
by the dispatch simulator.

Source paths under that commit:
- `RTS_Data/SourceData/gen.csv`
- `RTS_Data/timeseries_data_files/Load/REAL_TIME_regional_Load.csv`
- `RTS_Data/timeseries_data_files/WIND/REAL_TIME_wind.csv`
- `RTS_Data/timeseries_data_files/PV/REAL_TIME_pv.csv`
- `RTS_Data/timeseries_data_files/RTPV/REAL_TIME_rtpv.csv`
- `RTS_Data/timeseries_data_files/Hydro/REAL_TIME_hydro.csv`
