"""Driftwatch 1.0. Direct multivariate forecasts and chronological evaluation."""

import os

os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
import csv
import hashlib
import io
import itertools
import math
import re
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta

import numpy as np

LIMIT = 3 * 1024**2
MAX = 12000
VERSION = "1.0.0"
UCI = "Chen, S. (2017). Beijing Multi-Site Air Quality. UCI Machine Learning Repository. https://doi.org/10.24432/C5RK5G • CC BY 4.0 https://creativecommons.org/licenses/by/4.0/ • Aotizhongxin, Jan–Mar 2016, 7 columns, timestamps combined with assumed UTC+8."


class Invalid(ValueError):
    pass


@dataclass(frozen=True)
class Settings:
    season: int = 24
    horizon: int = 6
    cadence: int = 0
    threshold: int = 4
    level: int = 90

    def __post_init__(self):
        for k, a, b in [
            ("season", 2, 672),
            ("horizon", 1, min(24, self.season)),
            ("cadence", 0, 604800),
            ("threshold", 2, 10),
            ("level", 80, 95),
        ]:
            v = getattr(self, k)
            if type(v) != int or not a <= v <= b:
                raise Invalid(f"{k.capitalize()} must be an integer from {a} to {b}.")


def parse(raw, settings):
    if len(raw) > LIMIT:
        raise Invalid("CSV exceeds 3 MiB.")
    try:
        reader = csv.reader(
            io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True
        )
        headers = [h.strip() for h in next(reader, [])]
        if not headers or headers[0].lower() not in (
            "timestamp",
            "datetime",
            "time",
            "date",
        ):
            raise Invalid("Start with a timestamp column, followed by numeric sensors.")
        labeled = headers[-1].lower() == "label"
        names = headers[1:-1] if labeled else headers[1:]
        if not 1 <= len(names) <= 12 or len({h.lower() for h in headers}) != len(
            headers
        ):
            raise Invalid("Provide 1–12 sensors with unique column names.")
        if any(
            not re.fullmatch(r"[\w][\w .()/°%+\-]{0,47}", h)
            or h.lower() in ("label", "timestamp", "time", "date", "datetime")
            for h in names
        ):
            raise Invalid(
                "Use short sensor names starting with a letter, number or underscore. Only the final column may be label."
            )
        rows = []
        for line, r in enumerate(reader, 2):
            if not r:
                continue
            if len(rows) >= MAX:
                raise Invalid("Limit the input to 12,000 records.")
            if len(r) != len(headers):
                raise Invalid(f"Row {line} has the wrong number of fields.")
            try:
                stamp = r[0].strip()
                if not re.fullmatch(
                    r"\d{4}-\d{2}-\d{2}(?:[T ]\d\d:\d\d(?::\d\d(?:\.\d{1,6})?)?(?:Z|[+-]\d\d:\d\d)?)?",
                    stamp,
                ):
                    raise ValueError
                dt = datetime.fromisoformat(stamp)
                dt = dt.astimezone(UTC) if dt.tzinfo else dt.replace(tzinfo=UTC)
                if not 1900 <= dt.year <= 2200:
                    raise ValueError
            except (ValueError, OverflowError):
                raise Invalid(
                    f"Row {line} needs an ISO date or timestamp (1900–2200)."
                ) from None
            nums = []
            for name, v in zip(names, r[1:]):
                if v.strip().lower() in ("", "na", "nan", "null", "n/a"):
                    nums.append(np.nan)
                    continue
                try:
                    n = float(v)
                    if not math.isfinite(n) or abs(n) > 1e12:
                        raise ValueError
                except ValueError:
                    raise Invalid(
                        f"Row {line}, {name} needs a finite number within ±1e12 or an empty field."
                    ) from None
                nums.append(n)
            if labeled and r[-1].strip() not in ("0", "1"):
                raise Invalid(f"Row {line} needs label 0 or 1.")
            rows.append((dt, nums, int(r[-1]) if labeled else None))
    except (UnicodeError, csv.Error):
        raise Invalid("Expected valid UTF-8 comma-separated text.") from None
    if len(rows) < 100:
        raise Invalid("Provide at least 100 records spanning 240 or more grid steps.")
    unsorted = any(b[0] < a[0] for a, b in itertools.pairwise(rows))
    rows.sort(key=lambda r: r[0])
    first = rows[0][0]
    step = settings.cadence
    if not step:
        diffs = [
            round((b[0] - a[0]).total_seconds())
            for a, b in itertools.pairwise(rows[:41])
        ]
        common = Counter(d for d in diffs if d > 0).most_common(1)
        if not common or common[0][1] < 8 or common[0][0] > 604800:
            raise Invalid(
                "No stable cadence in the first 40 intervals. Set grid seconds manually."
            )
        step = common[0][0]
    # A late reading is never made available at an earlier tick.
    delta = timedelta(seconds=step)
    buckets = [-((first - r[0]) // delta) for r in rows]
    size = buckets[-1] + 1
    if not 240 <= size <= MAX:
        raise Invalid(
            f"Grid would contain {size:,} steps. Adjust cadence or select a span of 240–12,000 steps."
        )
    if not settings.cadence and buckets[40] >= int(0.6 * size):
        raise Invalid(
            "Cadence sample extends past training. Specify grid seconds manually."
        )
    y = np.full((size, len(names)), np.nan)
    labels = [None] * size
    shifted = 0
    for i, (dt, vals, label) in zip(buckets, rows):
        shifted += int(first + i * delta != dt)
        y[i] = np.where(np.isfinite(vals), vals, y[i])
        if labeled:
            labels[i] = max(labels[i] or 0, label)
    unique = len(set(buckets))
    quality = {
        "rows": len(rows),
        "steps": size,
        "seconds": step,
        "empty_ticks": size - unique,
        "merged": len(rows) - unique,
        "shifted": shifted,
        "reordered": unsorted,
        "missing": np.isnan(y).sum(axis=0).tolist(),
    }
    times = [
        (first + i * delta).isoformat().replace("+00:00", "Z")
        for i in range(size + settings.horizon)
    ]
    return y, names, times, labels, quality


def lag_matrix(filled, t, h, season):
    origin = t - h
    angle = 2 * np.pi * t / season
    return np.column_stack(
        (
            filled[origin],
            filled[origin - 1],
            filled[origin - 2],
            filled[t - season],
            np.sin(angle),
            np.cos(angle),
            np.sin(2 * angle),
            np.cos(2 * angle),
        )
    )


def direct(y, filled, train, end, settings, h, names):
    """Fit on targets strictly before train. All lags stop at t-h or earlier."""
    start = max(settings.season, h + 2) + int(
        np.max(np.argmax(np.isfinite(y[:train]), axis=0))
    )
    if start > train - 60:
        raise Invalid(
            "Too little training history. Reduce the season or fill early sensor gaps."
        )
    t = np.arange(start, len(y) + h)
    x = lag_matrix(filled, t, h, settings.season)
    pred = np.full((len(y) + h, len(names)), np.nan)
    radius = []
    med = []
    scale = []
    counts = []
    for j, name in enumerate(names):
        target = y[start:train, j]
        valid = np.isfinite(target)
        if valid.sum() < 60:
            raise Invalid(
                f"{name} needs 60 observed training targets after the lag warmup."
            )
        xx = x[: len(target)][valid]
        yy = target[valid]
        mean = xx.mean(0)
        sd = xx.std(0)
        sd[sd < 1e-10] = 1
        z = (xx - mean) / sd
        beta = np.linalg.solve(
            z.T @ z + 10 * np.eye(z.shape[1]), z.T @ (yy - yy.mean())
        )
        pred[start:, j] = yy.mean() + ((x - mean) / sd) @ beta
        cal = slice(train + h - 1, end)
        err = y[cal, j] - pred[cal, j]
        err = err[np.isfinite(err)]
        if len(err) < 20:
            raise Invalid(
                f"{name} needs at least 20 calibration observations. Add history or reduce horizon."
            )
        rank = math.ceil((len(err) + 1) * settings.level / 100)
        radius.append(np.sort(np.abs(err))[rank - 1])
        center = np.median(err)
        med.append(center)
        scale.append(
            max(1.4826 * np.median(abs(err - center)), 1e-9, 1e-9 * np.std(yy))
        )
        counts.append({"train": int(valid.sum()), "calibration": len(err)})
    return pred, np.array(radius), np.array(med), np.array(scale), counts


def numbers(a):
    return [float(x) if np.isfinite(x) else None for x in a]


def point(time, origin, p, r, last, seasonal):
    return {
        "time": time,
        "origin": origin,
        "ridge": p.tolist(),
        "low": (p - r).tolist(),
        "high": (p + r).tolist(),
        "naive": last.tolist(),
        "seasonal": seasonal.tolist(),
    }


def evaluate(raw, settings=Settings()):
    y, names, times, labels, quality = parse(raw, settings)
    n = len(y)
    h = settings.horizon
    s = settings.season
    train, end = int(n * 0.60), int(n * 0.75)
    test = end + h - 1
    if not np.isfinite(y[:train]).any(axis=0).all():
        raise Invalid("Each sensor needs observed training data.")
    # Forward fill features only. Keep leading gaps and missing targets missing.
    idx = np.maximum.accumulate(
        np.where(np.isfinite(y), np.arange(n)[:, None], 0), axis=0
    )
    filled = np.take_along_axis(y, idx, axis=0)
    future = []
    for lead in range(1, h + 1):
        pred, radius, center, scale, counts = direct(
            y, filled, train, end, settings, lead, names
        )
        future.append(
            point(
                times[n + lead - 1],
                times[n - 1],
                pred[-1],
                radius,
                filled[-1],
                filled[n + lead - 1 - s],
            )
        )
    predictions = {
        "ridge": pred[test:n],
        "naive": filled[test - h : n - h],
        "seasonal": filled[test - s : n - s],
    }
    metrics = []
    for j, name in enumerate(names):
        real = y[test:, j]
        observed = np.isfinite(real)
        if not observed.any():
            raise Invalid(f"{name} has no observed values in the test window.")
        stats = dict(
            **counts[j],
            test=int(observed.sum()),
            bias=float(center[j]),
            scale=float(scale[j]),
            radius=float(radius[j]),
        )
        for model, values in predictions.items():
            error = real[observed] - values[observed, j]
            stats[model] = {
                "mae": float(abs(error).mean()),
                "rmse": float(np.sqrt(np.mean(error**2))),
            }
            if model == "ridge":
                stats["coverage"] = float(np.mean(abs(error) <= radius[j]))
        metrics.append(stats)
    points = []
    tp = fp = fn = tn = 0
    for t in range(test, n):
        p = point(times[t], times[t - h], pred[t], radius, filled[t - h], filled[t - s])
        residual = y[t] - pred[t]
        z = (residual - center) / scale
        available = np.isfinite(z).any()
        top = int(np.nanargmax(abs(z))) if available else None
        flag = bool(available and abs(z[top]) >= settings.threshold)
        if labels[t] is not None and available:
            if labels[t]:
                tp, fn = tp + int(flag), fn + int(not flag)
            else:
                fp, tn = fp + int(flag), tn + int(not flag)
        p.update(
            actual=numbers(y[t]),
            residual=numbers(residual),
            score=numbers(z),
            top=top,
            flag=flag if available else None,
            label=labels[t],
            age=(t - h - idx[t - h]).tolist(),
        )
        points.append(p)
    detection = None
    if labels[0] is not None:
        detection = {
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "tn": tn,
            "precision": tp / (tp + fp) if tp + fp else None,
            "recall": tp / (tp + fn) if tp + fn else None,
        }
    return {
        "version": VERSION,
        "numpy": np.__version__,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "settings": asdict(settings),
        "quality": quality,
        "names": names,
        "metrics": metrics,
        "detection": detection,
        "windows": {
            "train": [times[0], times[train - 1]],
            "calibration": [times[train + h - 1], times[end - 1]],
            "test": [times[test], times[n - 1]],
        },
        "points": points,
        "future": future,
    }
