import hashlib
import io
import json
import threading
import unittest
import zipfile
from datetime import datetime, timedelta
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path

import numpy as np

from app import Handler
from engine import (
    LIMIT,
    Invalid,
    Settings,
    alarm_reasons,
    evaluate,
    interval_metrics,
    parse,
    rolling_radii,
)
from report import archive

DATA = Path(__file__).resolve().parents[1] / "data"
PUMP = (DATA / "pump.csv").read_bytes()


def series(values, offsets=None):
    start = datetime(2024, 1, 1)
    if offsets is None:
        offsets = range(len(values))
    return (
        "timestamp,x\n"
        + "".join(
            f"{(start + timedelta(hours=i)).isoformat()},{v}\n"
            for i, v in zip(offsets, values)
        )
    ).encode()


class Inputs(unittest.TestCase):
    def test_reject(self):
        for bad in [
            b"",
            b"\xff",
            b"x" * (LIMIT + 1),
            b"time,=bad\n",
            b"time,x,X\n",
            b"time,x\nbad,1",
            b"time,x\n2020-01-01,inf",
            b"time,x\n2020-01-01",
            b"time,x,label\n2020-01-01,1,2",
            b'time,x\n"unterminated',
            series(range(50)),
            series([""] * 500),
            series([0] * 300 + [""] * 200),
            series(["1e15"] * 300),
            series(range(300), [*range(299), 18000]),
        ]:
            with self.subTest(sample=bad[:30]), self.assertRaises(Invalid):
                evaluate(bad)

    def test_settings(self):
        for params in [
            {"horizon": 0},
            {"season": 4, "horizon": 5},
            {"level": 96},
            {"cadence": -1},
            {"threshold": 2.5},
        ]:
            with self.assertRaises(Invalid):
                Settings(**params)

    def test_grid(self):
        raw = (
            series(range(300))
            + b"2024-01-01T00:01,331\n2024-01-01T01:00Z,\n2024-01-01T05:00+02:00,333\n"
        )
        y, _, _, _, q = parse(raw, Settings())
        self.assertEqual(y[:4, 0].tolist(), [0, 1, 2, 333])
        self.assertEqual((q["merged"], q["shifted"], q["reordered"]), (3, 1, True))
        # Drop the reading exactly at 1h. A late sample enters the next tick only.
        y, *_ = parse(raw.replace(b"2024-01-01T01:00:00,1\n", b""), Settings())
        self.assertEqual(y[:2, 0].tolist(), [0, 331])

    def test_cadence_uses_prefix(self):
        raw = series(range(400), list(range(41)) + list(range(42, 760, 2)))
        self.assertEqual(parse(raw, Settings())[-1]["seconds"], 3600)

    def test_ambiguous_cadence(self):
        raw = series(range(300), [i * (i + 1) / 2 for i in range(300)])
        with self.assertRaisesRegex(Invalid, "cadence"):
            parse(raw, Settings())
        self.assertEqual(parse(raw, Settings(cadence=36000))[-1]["seconds"], 36000)


class Backtest(unittest.TestCase):
    def test_mutate_after_origin(self):
        a = list(range(480))
        before = evaluate(series(a))
        # Targets 365..385 at h=6 all have origins <=379.
        after = evaluate(series(a[:380] + [9000] * 100))
        for x, y in zip(before["points"][:21], after["points"][:21]):
            for field in ("ridge", "seasonal", "naive", "low", "high"):
                self.assertEqual(x[field], y[field])
        self.assertNotEqual(before["points"][21]["ridge"], after["points"][21]["ridge"])
        self.assertEqual(
            before["points"][0]["origin"], before["windows"]["calibration"][1]
        )

    def test_labels_do_not_train(self):
        rows = PUMP.splitlines()
        flipped = b"\n".join(
            [rows[0]]
            + [r[:-1] + (b"0" if r.endswith(b"1") else b"1") for r in rows[1:]]
        )
        a, b = evaluate(PUMP), evaluate(flipped)
        for k in ("future", "metrics"):
            self.assertEqual(a[k], b[k])
        self.assertNotEqual(a["detection"], b["detection"])
        for x, y in zip(a["points"], b["points"]):
            self.assertEqual(x["score"], y["score"])
            self.assertEqual(x["reason"], y["reason"])

    def test_observed_only(self):
        v = list(range(480))
        v[359] = v[365] = ""
        r = evaluate(series(v))
        p = r["points"][0]
        self.assertIsNone(p["flag"])
        self.assertEqual(p["age"], [1])
        self.assertEqual(p["naive"], [358])
        self.assertEqual(p["seasonal"], [341])
        self.assertEqual(r["metrics"][0]["test"], 114)
        self.assertEqual(r["future"][-1]["seasonal"], [461])
        self.assertTrue(
            all(x["origin"] == r["windows"]["test"][1] for x in r["future"])
        )

    def test_interval_rank_and_metrics(self):
        values = [7] * 480
        values[310:314] = [10, 11, 11, 12]
        values[-1] = 21
        r = evaluate(series(values), Settings(horizon=1, level=95))
        m = r["metrics"][0]
        # 72 errors. Rank ceil(73 * .95) = 70. Last four are 3, 4, 4, 5.
        self.assertEqual(m["radius"], 4)
        self.assertAlmostEqual(m["ridge"]["mae"], 14 / 120)
        self.assertAlmostEqual(m["coverage"], 119 / 120)
        self.assertTrue(r["points"][-1]["flag"])

    def test_recent_errors_observed_at_origin(self):
        errors = np.arange(1.0, 106.0).reshape(-1, 1)
        errors[2, 0] = np.nan
        # Remove older errors only after collecting 100 valid residuals.
        radii = rolling_radii(errors, np.array([100, 101, 104]), 90)
        self.assertEqual(radii[:, 0].tolist(), [92, 93, 96])
        errors[102:] = 9999
        self.assertEqual(rolling_radii(errors, np.array([101]), 90)[0, 0], 93)

    def test_delayed_updates_and_forward_bands(self):
        # A constant fit keeps predictor changes from obscuring the delay.
        base = evaluate(series([7] * 480))
        changed = evaluate(series([7] * 380 + [25] * 100))
        a, b = base["points"], changed["points"]
        for i in range(21):
            self.assertEqual(a[i]["high"], b[i]["high"])
        self.assertTrue(any(p["high"] != q["high"] for p, q in zip(a[21:], b[21:])))
        for p in changed["future"]:
            self.assertEqual(p["low"], [-2])
            self.assertEqual(p["high"], [16])
        for p, q in zip(a[:15], b[:15]):
            self.assertEqual(p["reason"], q["reason"])

    def test_interval_score(self):
        stats = interval_metrics(np.array([1, -4]), np.array([2, 3]), 90)
        self.assertEqual(stats["coverage"], 0.5)
        self.assertEqual(stats["width"], 5)
        self.assertAlmostEqual(stats["interval_score"], 15)

    def test_flatline_is_causal_and_resets(self):
        y = np.array([1, 2, 3, 4, 5, 7, 7, 7, 7, np.nan, 7, 7, 7, 7])[:, None]
        reasons, on, _ = alarm_reasons(y, np.zeros_like(y), 4, 5)
        self.assertTrue(on[0])
        self.assertEqual(np.flatnonzero(reasons[:, 0]).tolist(), [8, 13])
        self.assertEqual(reasons[8, 0], "Flatline")
        _, on, _ = alarm_reasons(y, np.zeros_like(y), 4, 9)
        self.assertFalse(on[0])

    def test_sustained_limit_uses_calibration_only(self):
        z = np.array(
            [-3, -3, -3, -3, 2.5, 2.5, 2.5, 2.5, np.nan, 3.1, -3.1, -3.1, -3.1, -3.1]
        )[:, None]
        y = np.arange(len(z))[:, None]
        reasons, _, limit = alarm_reasons(y, z, 4, 4)
        self.assertEqual(limit[0], 3)
        self.assertEqual(np.flatnonzero(reasons[:, 0]).tolist(), [13])
        self.assertEqual(reasons[13, 0], "Sustained")

    def test_examples(self):
        r = evaluate(PUMP)
        self.assertEqual(
            (r["residual_detection"]["tp"], r["residual_detection"]["fp"]), (10, 8)
        )
        self.assertEqual((r["detection"]["tp"], r["detection"]["fp"]), (10, 13))
        self.assertEqual(r["quality"]["empty_ticks"], 9)
        self.assertAlmostEqual(r["metrics"][0]["ridge"]["mae"], 1.578816, places=5)
        r = evaluate((DATA / "beijing.csv").read_bytes())
        self.assertIsNone(r["detection"])
        self.assertEqual(r["metrics"][0]["test"], 509)
        self.assertAlmostEqual(r["metrics"][0]["naive"]["mae"], 36.27112, places=4)
        r = evaluate((DATA / "drift.csv").read_bytes())
        self.assertEqual(r["residual_detection"]["fn"], 41)
        self.assertEqual(r["detection"]["fn"], 16)


class Endpoints(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def post(self, path, body=PUMP, **headers):
        c = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        c.request("POST", path, body, {"Content-Type": "text/csv", **headers})
        res = c.getresponse()
        data = res.read()
        c.close()
        return res.status, data

    def test_errors(self):
        self.assertEqual(self.post("/api/run", b"bad")[0], 422)
        self.assertEqual(self.post("/api/run?threshold=3&threshold=4")[0], 422)
        self.assertEqual(self.post("/api/run?horizon=x")[0], 400)
        self.assertEqual(self.post("/api/run", Origin="http://invalid.test")[0], 403)
        self.assertEqual(
            self.post("/api/run", **{"Content-Type": "text/plain"})[0], 415
        )
        self.assertEqual(self.post("/missing")[0], 404)

    def test_export(self):
        code, data = self.post("/api/export?horizon=3")
        self.assertEqual(code, 200)
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            raw = z.read("input.csv")
            cfg = Settings(**json.loads(z.read("settings.json")))
            result = json.loads(z.read("evaluation.json"))
            self.assertEqual(result["sha256"], hashlib.sha256(raw).hexdigest())
            self.assertEqual(cfg.horizon, 3)
            self.assertEqual(len(z.read("future.csv").splitlines()), 13)
            self.assertEqual(archive(raw, evaluate(raw, cfg)), data)
