# Data and attribution

## Beijing air quality

Chen, S. (2017). [Beijing Multi-Site Air Quality](https://doi.org/10.24432/C5RK5G) [Dataset]. UCI Machine Learning Repository. [UCI record and permission](https://archive.ics.uci.edu/dataset/501/beijing+multi+site+air+quality+data) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

The UCI record identifies the Beijing Municipal Environmental Monitoring Center and China Meteorological Administration as the air and weather data sources. The public file has no verified anomaly labels.

Changes in `data/beijing.csv` include filtering to Aotizhongxin for January through March 2016 (2,184 hourly records), retaining seven measurements, combining date and hour into ISO timestamps and assuming local UTC+08:00. Original NA markers remain. PM2.5, PM10, NO2 and O3 concentrations use µg/m³, TEMP uses °C, PRES uses hPa and WSPM uses m/s. The adaptation remains under CC BY 4.0. No endorsement is implied.

Run `python fixtures.py --uci` to regenerate all examples. This optional step reads the [UCI download](https://archive.ics.uci.edu/static/public/501/beijing+multi+site+air+quality+data.zip) into memory, checks SHA-256 before opening the nested data archive and reads one CSV. No other files from the upstream package are distributed.

- Upstream ZIP SHA-256 `b04da438b2f331ac0ffd45aebdfec0d20d2367feb5f6948c4b1f7ce1191e33c4`
- Adapted CSV SHA-256 `f5867cc67b873e84f971332b865c712332a3fab1a7d17d729032fbe01c59bb48`

## Synthetic plant

Run `python fixtures.py` offline to regenerate both original MIT-licensed examples. Each simulates 960 hourly ticks starting at 2025-01-01 00:00 UTC. Four channels share daily loading, a weekly component, a noisy autoregressive drive and independent disturbances. The values are illustrative and have no physical calibration. Nine rows are dropped, some samples arrive 90 seconds before their tick and individual measurements are blanked. All fault intervals use zero-based ticks with an excluded upper bound.

| File and seed | Ticks | Change |
|---|---|---|
| pump, 104 | [746,747) | Flow +15 |
| pump, 104 | [789,792) | Pressure −0.98 |
| pump, 104 | [837,839) | Flow −17 and motor temperature +7 |
| pump, 104 | [882,883) | Vibration +0.72 |
| pump, 104 | [928,931) | Flow +12 |
| drift, 421 | [762,802) | Temperature bias increases 0.19 each hour |
| drift, 421 | [883,910) | Flow stuck at 55 |

The reference label is 1 on affected ticks and 0 on other recorded rows. The solver never sees labels. All planted faults lie in the test window. Later lagged inputs can contain earlier faults, so secondary alarms count as false positives when the later tick itself is unlabeled for faults. A missing reading has no residual even if a fault is present.
