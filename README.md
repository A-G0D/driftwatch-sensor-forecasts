# Driftwatch

A local Python and browser application for investigating sensor forecasts. Compare a multivariate ridge model with persistence and seasonal baselines, inspect the largest surprises across channels and export a replayable evaluation. Runs on CPU with one third-party runtime dependency.

## Run

Use Python 3.12 and a modern browser. From the repository root on Linux or macOS, run

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python app.py
```

Open [127.0.0.1:8000](http://127.0.0.1:8000/). Supply `--port 8090` if needed. Stop with Ctrl+C. The included examples work offline after installation.

1. **Investigate** starts on a synthetic pump fault. Click a flagged time to inspect its leading sensor, then choose another deviation in the inspector. The line shows the observed reading against a forecast made earlier. Blue heat cells indicate negative standardized residuals and orange cells indicate positive ones. Gray cells mark missing values. Click a cell to select its sensor and time. Drag horizontally to zoom, pan with the slider or use the arrow keys on the trace.
2. **Forecast** shows the next 1 through H steps from the end of the file, including per-lead intervals and both baselines.
3. **Evaluation** shows errors, measured coverage, chronological boundaries, data quality and label-based detection counts where available. Compare like units within a sensor.
4. **Import CSV** accepts local data. **Run settings** changes horizon, period, cadence, interval and detection threshold. Changing the dataset resets the settings. **Export run** creates a ZIP including your exact original CSV. Check its contents before sharing.

The local server processes submitted bytes in memory and keeps no run database. A reload resets the UI. There is no telemetry, account, external model service or automatic dataset fetch. The loopback HTTP server is intended for a single trusted workstation. Keep it off public networks. It provides neither authentication nor encrypted transport. Use non-sensitive data.

## CSV contract

```csv
timestamp,Flow,Pressure,Motor temp,Vibration,label
2025-01-01T00:00:00Z,47.8,3.1,38.4,1.45,0
2025-01-01T01:00:00Z,48.1,,38.6,1.43,0
```

The two rows illustrate the schema. Use [the complete synthetic CSV](data/pump.csv) for a working example.

- UTF-8 comma-separated text, optional BOM, ≤3 MiB, 100–12,000 records and 240–12,000 ticks after regularization. The first header is timestamp, datetime, time or date. Provide ISO dates or timestamps in 1900–2200. Naive timestamps are treated as UTC. Convert local times with ambiguous clock changes to explicit offsets first.
- Include 1–12 numeric channels, unique ignoring case, headers up to 48 characters beginning with a letter, digit or underscore. Allowed punctuation includes spaces, periods, parentheses, slashes, degree and percent signs, plus and minus. Values must be finite within ±10¹². Empty, NA, NaN, N/A and null mark missing values. Reserve the optional final label column for 0/1 timestamp truth. Exclude future-derived values, target proxies unavailable at issue time and any other annotations.
- Grid seconds 0 uses the most frequent positive rounded whole-second difference among the first 40 sorted intervals. It must appear at least eight times and the prefix must lie in training. Override with 1–604800 seconds if this misrepresents the cadence. The UTC grid starts at the first record. Off-grid readings move **up** to the next tick. Within a tick the last available value per sensor wins in stable time order, with labels combined by maximum. This can merge samples and change the meaning of a measurement. Review the input quality counts.
- Gaps remain missing targets. Features use previous available observations only, without interpolation or a staleness cutoff. Origin age appears in the inspector and export. Long gaps may make a forecast unusable. Each sensor needs 60 training targets after lag warmup, 20 calibration targets and one test observation. Add history or reduce season and horizon if these checks fail.

## What is evaluated

For N regular ticks, use zero-based indices A = floor(0.60N), B = floor(0.75N). For a lead h, fit on targets before A, calibrate on [A+h−1, B), then test on [B+h−1, N). This skips h−1 targets at each boundary. The first calibration origin is A−1 and the first test origin is B−1. The displayed test uses h = H. Origins advance one tick at a time and can use earlier observed test readings as they arrive. Coefficients, scaling, interval widths and score calibration stay frozen. Future forecasts use the same training prefix with separate fits for each lead, all issued at N−1.

For target t the origin is t−h. Persistence takes the latest available value at the origin. Seasonal persistence takes the latest available value at t−S. The horizon H is 1–24 and cannot exceed the season S of 2–672 ticks. The direct ridge regression uses all channels at origin, one and two ticks earlier, and t−S, plus sine and cosine of the first two seasonal harmonics at t. Each output has its own training-only feature means and scales, centered target, unpenalized intercept and fixed L2 penalty 10 on the sum-of-squares objective. Training starts once every lag has history. There are no pretrained weights or test-based model selection. All models use the same observed targets for MAE and RMSE.

For each sensor and lead the symmetric interval radius is the absolute calibration error at one-based sorted rank ceil((m+1) × level/100), with m observed calibration errors. Measured coverage is the fraction of observed test targets inside this band. Dependence, drift and overlapping forecast horizons preclude a general coverage guarantee. The intervals are marginal per sensor. They are neither simultaneous bounds nor physical constraints.

Anomaly scores center each signed ridge residual on its calibration median and divide by max(1.4826 × MAD, 10⁻⁹, 10⁻⁹ × training target standard deviation). The largest absolute score determines the leading sensor. Any score magnitude at or above the configured threshold flags the tick. Scores indicate where observations diverge from forecasts. They cannot establish root cause. Near-constant calibration residuals can produce extreme scores, and more sensors give more opportunities for false alerts. Detection is pointwise on labeled test ticks with at least one observed sensor. No event extension or post hoc adjustment is used. Undefined precision or recall displays as a dash.

## Reproduce and test

```sh
python benchmark.py
python -m unittest discover -s tests -v
python report.py data/pump.csv --out first.zip
python -m zipfile -e first.zip replay
python report.py replay/input.csv --settings replay/settings.json --out second.zip
```

The CLI and browser call the same engine. Use a fresh output name. A run contains input.csv, settings.json, evaluation.json with SHA-256, engine and NumPy versions, windows, quality, results and full predictions, plus long-form points.csv and future.csv and a readme. Sensor arrays follow the names field. The top sensor index is zero-based. Compare evaluation.json allowing floating-point differences across BLAS implementations. Treat imported CSV as untrusted text when opening it outside the app.

For a browser test, keep the server running. In another activated environment with Chromium on PATH, run

```sh
python -m pip install playwright
python tests/browser.py http://127.0.0.1:8000
```

With no system Chromium, run `python -m playwright install chromium` first. The script checks the actual page, linked charts, drag zoom, flagged times, forecast and metrics, malformed and valid uploads, rerun, ZIP contents and narrow viewport layout.

### Default benchmark

Python 3.12 with NumPy 2.3.5, hourly grid, H = 6, S = 24, nominal 90% intervals, threshold 4. Selected results follow. Use `python benchmark.py` for all 15 channels.

| Example and sensor | Observed test targets | Ridge MAE | Naive MAE | Seasonal MAE | Ridge coverage |
|---|---:|---:|---:|---:|---:|
| Pump flow | 231 | 1.579 | 8.704 | 2.190 | 72.7% |
| Drift flow | 231 | 1.639 | 7.324 | 2.249 | 74.0% |
| Beijing PM2.5 | 509 | 46.023 | 36.271 | 73.456 | 91.4% |
| Beijing temperature | 541 | 2.415 | 4.781 | 2.631 | 79.9% |

| Fixture | TP | FP | FN | TN | Precision | Recall |
|---|---:|---:|---:|---:|---:|---:|
| Short pump faults | 10 | 8 | 0 | 213 | 55.6% | 100.0% |
| Drift and flatline | 26 | 1 | 41 | 163 | 96.3% | 38.8% |

Persistence wins on PM2.5 here. A fixed point threshold misses much of the slow drift and flatline. Each example has only one test block. Synthetic signals and one station over one quarter cannot establish deployment performance. Repeated tuning after viewing test results makes that block exploratory. Reserve fresh later observations for a final assessment.

## Provenance and reading

- Original code, UI and synthetic fixtures use the [MIT license](LICENSE). [Data provenance and fault map](DATA.md) covers the separately licensed [Beijing dataset](https://doi.org/10.24432/C5RK5G), CC BY 4.0.
- External software is installed separately. [Python](https://docs.python.org/3/license.html) uses the PSF license, [NumPy](https://numpy.org/doc/stable/license.html) is BSD-3-Clause and optional [Playwright for Python](https://github.com/microsoft/playwright-python/blob/main/LICENSE) is Apache-2.0. The frontend uses browser APIs, system fonts and original inline vector paths. No model binaries, vendored libraries or third-party UI assets are included.
- Method references include [Hyndman and Athanasopoulos, sections 5.2 and 5.10](https://otexts.com/fpp3/toolbox.html) for simple methods and rolling origins, [Hoerl and Kennard](https://doi.org/10.1080/00401706.1970.10488634) for ridge regression, [Angelopoulos and Bates](https://arxiv.org/abs/2107.07511) for calibration ranks and [NIST](https://www.itl.nist.gov/div898/handbook/eda/section3/eda35h.htm) for robust outlier labeling.
