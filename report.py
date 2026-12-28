"""Emit a portable, deterministic evaluation archive."""

import argparse
import csv
import io
import json
import zipfile
from pathlib import Path

from engine import UCI, Settings, evaluate


def encode(obj):
    return json.dumps(obj, allow_nan=False, separators=(",", ":")).encode()


def archive(raw, result):
    files = {
        "input.csv": raw,
        "settings.json": encode(result["settings"]),
        "evaluation.json": encode(result),
    }
    for section in ("points", "future"):
        out = io.StringIO()
        w = csv.writer(out, lineterminator="\n")
        columns = ["ridge", "low", "high", "naive", "seasonal"]
        if section == "points":
            columns += ["actual", "residual", "score", "age", "reason"]
        w.writerow(
            ["timestamp", "origin", "sensor", *columns, "flag_any_sensor", "label"]
        )
        for p in result[section]:
            for i, name in enumerate(result["names"]):
                w.writerow(
                    [
                        p["time"],
                        p["origin"],
                        name,
                        *(p[c][i] for c in columns),
                        p.get("flag"),
                        p.get("label"),
                    ]
                )
        files[section + ".csv"] = out.getvalue().encode()
    files["README.txt"] = f"""Driftwatch {result["version"]} / NumPy {result["numpy"]}
Original input included. Inspect before sharing and use a plain text reader for untrusted CSV.
SHA256 {result["sha256"]}
Unpack, then run from the matching source directory:
python report.py PATH/input.csv --settings PATH/settings.json --out rerun.zip
Compare evaluation.json, allowing small numerical differences across BLAS implementations.
points.csv is rolling-origin holdout, future.csv is fixed-origin outlook. All times UTC.
age is the number of ticks since a real sensor value at the origin.
score is signed (residual - calibration median) / floored scaled MAD.
reason identifies a sensor rule (Residual, Sustained, Flatline) or is blank.
flag_any_sensor applies to the tick. Missing targets have no score.
evaluation.json includes fixed-reference metrics and residual-only detection.
Interval radii average fixed calibration and the last {result["window"]} available
absolute errors at the origin per sensor and lead. No coverage guarantee.
For the bundled beijing.csv example only: {UCI}
""".encode()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, content in files.items():
            z.writestr(
                zipfile.ZipInfo(name), content, compress_type=zipfile.ZIP_DEFLATED
            )
    return buf.getvalue()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("csv", type=Path)
    parser.add_argument("--settings", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    raw = args.csv.read_bytes()
    cfg = (
        Settings(**json.loads(args.settings.read_text()))
        if args.settings
        else Settings()
    )
    result = evaluate(raw, cfg)
    with args.out.open("xb") as out:
        out.write(archive(raw, result))
    print(
        json.dumps(
            {name: row for name, row in zip(result["names"], result["metrics"])},
            indent=2,
        )
    )
    print("Detection", result["detection"])
