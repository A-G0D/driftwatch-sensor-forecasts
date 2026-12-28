"""Driftwatch 1.1. Direct multivariate forecasts and chronological evaluation."""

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
VERSION = "1.1.0"
WINDOW = 100
RUN = 4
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


def rolling_radii(errors, origins, level):
    """Use at most WINDOW finite errors known at each origin, inclusively.

    errors and origins share a zero-based timeline. Pass only residuals
    starting at the first eligible calibration target.
    """
    result = np.empty((len(origins), errors.shape[1]))
    for j, series in enumerate(errors.T):
        indices = np.flatnonzero(np.isfinite(series))
        values = np.abs(series[indices])
        counts = indices.searchsorted(origins, side="right")
        for k, count in enumerate(counts):
            recent = values[max(0, count - WINDOW) : count]
            rank = math.ceil((len(recent) + 1) * level / 100)
            result[k, j] = np.partition(recent, rank - 1)[rank - 1]
    return result


def interval_metrics(errors, radii, level):
    """Mean interval score penalizes both width and misses. Lower is better."""
    misses = np.maximum(np.abs(errors) - radii, 0)
    return {
        "coverage": float(np.mean(misses == 0)),
        "width": float(np.mean(2 * radii)),
        "interval_score": float(np.mean(2 * radii + 2 * misses / (1 - level / 100))),
    }


def alarm_reasons(y, z, threshold, cal_end):
    """Detect persistence using trailing observations only. Gaps break runs."""

    def streak(mask):
        result = np.zeros_like(mask, dtype=bool)
        result[RUN - 1 :] = np.lib.stride_tricks.sliding_window_view(
            mask, RUN, axis=0
        ).all(axis=-1)
        return result

    flat = streak(np.isfinite(y))
    flat[RUN - 1 :] &= (
        np.ptp(np.lib.stride_tricks.sliding_window_view(y, RUN, axis=0), axis=-1) == 0
    )
    # Skip flatline detection on channels where such runs already occur.
    enabled = ~flat[:cal_end].any(axis=0)
    # A persistent offset should exceed the strongest ordinary run of the
    # same duration in calibration. NaNs break runs in either direction.
    chunks = np.lib.stride_tricks.sliding_window_view(z[:cal_end], RUN, axis=0)
    strength = np.maximum(chunks.min(axis=-1), -chunks.max(axis=-1))
    limit = np.fmax.reduce(strength, axis=0, initial=threshold / 2)
    sustained = streak(z > limit) | streak(z < -limit)
    reasons = np.full(y.shape, None, dtype=object)
    reasons[sustained] = "Sustained"
    reasons[np.abs(z) >= threshold] = "Residual"
    reasons[flat & enabled] = "Flatline"
    return reasons, enabled, limit


def detection_summary(points, old=False):
    counts = {"tp": 0, "fp": 0, "fn": 0, "tn": 0}
    for p in points:
        if p["label"] is None or p["flag"] is None:
            continue
        flag = p["residual_flag"] if old else p["flag"]
        if p["label"]:
            counts["tp" if flag else "fn"] += 1
        else:
            counts["fp" if flag else "tn"] += 1
    tp, fp, fn = counts["tp"], counts["fp"], counts["fn"]
    return {
        **counts,
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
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
        cal_start = train + lead - 1
        errors = y[cal_start:] - pred[cal_start:n]
        # Only H needs a complete backtest. Earlier leads need the final origin.
        origins = np.arange(end - 1, n) if lead == h else np.array([n - 1])
        rolling = rolling_radii(errors, origins - cal_start, settings.level)
        # Give the fixed reference and recent window equal influence.
        rolling = (rolling + radius) / 2
        future.append(
            point(
                times[n + lead - 1],
                times[n - 1],
                pred[-1],
                rolling[-1],
                filled[-1],
                filled[n + lead - 1 - s],
            )
        )
    predictions = {
        "ridge": pred[test:n],
        "naive": filled[test - h : n - h],
        "seasonal": filled[test - s : n - s],
    }
    z_all = (y - pred[:n] - center) / scale
    z_all[:cal_start] = np.nan
    reasons, enabled, limit = alarm_reasons(y, z_all, settings.threshold, end)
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
                stats.update(
                    interval_metrics(
                        error, rolling[: n - test, j][observed], settings.level
                    )
                )
                stats["fixed"] = interval_metrics(error, radius[j], settings.level)
                stats["flatline_enabled"] = bool(enabled[j])
                stats["run_limit"] = float(limit[j])
        metrics.append(stats)
    points = []
    for t in range(test, n):
        p = point(
            times[t],
            times[t - h],
            pred[t],
            rolling[t - test],
            filled[t - h],
            filled[t - s],
        )
        residual = y[t] - pred[t]
        z = z_all[t]
        available = np.isfinite(z).any()
        triggered = reasons[t].astype(bool)
        flag = bool(triggered.any())
        top = (
            int(
                np.nanargmax(
                    np.where(triggered if flag else np.isfinite(z), np.abs(z), np.nan)
                )
            )
            if available
            else None
        )
        p.update(
            actual=numbers(y[t]),
            residual=numbers(residual),
            score=numbers(z),
            reason=reasons[t].tolist(),
            residual_flag=bool(np.any(abs(z) >= settings.threshold))
            if available
            else None,
            top=top,
            flag=flag if available else None,
            label=labels[t],
            age=(t - h - idx[t - h]).tolist(),
        )
        points.append(p)
    labeled = labels[0] is not None
    return {
        "version": VERSION,
        "numpy": np.__version__,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "settings": asdict(settings),
        "quality": quality,
        "names": names,
        "metrics": metrics,
        "detection": detection_summary(points) if labeled else None,
        "residual_detection": detection_summary(points, old=True) if labeled else None,
        "window": WINDOW,
        "run_length": RUN,
        "windows": {
            "train": [times[0], times[train - 1]],
            "calibration": [times[train + h - 1], times[end - 1]],
            "test": [times[test], times[n - 1]],
        },
        "points": points,
        "future": future,
    }
