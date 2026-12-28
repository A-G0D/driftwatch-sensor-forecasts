"""Generate the examples. No network access unless --uci is passed."""

import argparse
import csv
import hashlib
import io
import math
import random
import urllib.request
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

DATA = Path(__file__).parent / "data"
URL = "https://archive.ics.uci.edu/static/public/501/beijing+multi+site+air+quality+data.zip"
DIGEST = "b04da438b2f331ac0ffd45aebdfec0d20d2367feb5f6948c4b1f7ce1191e33c4"


def beijing(raw):
    if hashlib.sha256(raw).hexdigest() != DIGEST:
        raise ValueError("UCI archive changed. Inspect provenance before updating.")
    inner = zipfile.ZipFile(io.BytesIO(raw)).read("PRSA2017_Data_20130301-20170228.zip")
    archive = zipfile.ZipFile(io.BytesIO(inner))
    src = archive.read(
        "PRSA_Data_20130301-20170228/PRSA_Data_Aotizhongxin_20130301-20170228.csv"
    )
    fields = ["PM2.5", "PM10", "NO2", "O3", "TEMP", "PRES", "WSPM"]
    with (DATA / "beijing.csv").open("w", newline="") as out:
        w = csv.writer(out, lineterminator="\n")
        w.writerow(["timestamp", *fields])
        for row in csv.DictReader(io.StringIO(src.decode())):
            if row["year"] != "2016" or int(row["month"]) > 3:
                continue
            t = datetime(*(int(row[k]) for k in ("year", "month", "day", "hour")))
            w.writerow([t.isoformat() + "+08:00", *(row[k] for k in fields)])


def plant(gradual=False, *, seed=None, directory=DATA):
    rng = random.Random((421 if gradual else 104) if seed is None else seed)
    start = datetime(2025, 1, 1)
    drive = 0
    with (directory / ("drift.csv" if gradual else "pump.csv")).open(
        "w", newline=""
    ) as out:
        w = csv.writer(out, lineterminator="\n")
        w.writerow(
            ["timestamp", "Flow", "Pressure", "Motor temp", "Vibration", "label"]
        )
        for i in range(960):
            phase = 2 * math.pi * (i - 5) / 24
            drive = 0.8 * drive + rng.gauss(0, 0.48)
            load = (
                math.sin(phase)
                + 0.18 * math.sin(2 * phase)
                + 0.12 * math.cos(phase / 7)
            )
            vals = [
                56 + 9 * load + drive + rng.gauss(0, 0.7),
                3.4 + 0.38 * load + 0.1 * drive + rng.gauss(0, 0.046),
                41 + 4 * math.sin(phase - 0.6) + drive + rng.gauss(0, 0.42),
                1.7 + 0.23 * load + rng.gauss(0, 0.056),
            ]
            truth = 0
            if gradual:
                if 762 <= i < 802:
                    vals[2] += (i - 761) * 0.19
                    truth = 1
                if 883 <= i < 910:
                    vals[0] = 55
                    truth = 1
            else:
                for a, b, ch, delta in [
                    (746, 747, 0, 15),
                    (789, 792, 1, -0.98),
                    (837, 839, 0, -17),
                    (837, 839, 2, 7),
                    (882, 883, 3, 0.72),
                    (928, 931, 0, 12),
                ]:
                    if a <= i < b:
                        vals[ch] += delta
                        truth = 1
            if i in (102, 103, 335, 521, 711, 813, 814, 815, 915):
                continue
            vals = [round(v, 3) for v in vals]
            if i % 113 == 34:
                vals[1] = ""
            if i % 147 == 71:
                vals[3] = ""
            t = start + timedelta(hours=i, seconds=-90 if i % 41 == 9 else 0)
            w.writerow([t.isoformat() + "Z", *vals, truth])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--uci", action="store_true")
    args = p.parse_args()
    plant()
    plant(True)
    if args.uci:
        beijing(urllib.request.urlopen(URL, timeout=30).read())
