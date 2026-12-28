"""Reproduce the paired fixed and rolling comparison on all examples."""

from pathlib import Path
from tempfile import TemporaryDirectory

from engine import evaluate
from fixtures import plant


def compare():
    files = sorted((Path(__file__).parent / "data").glob("*.csv"))
    print(
        "dataset,sensor,n,ridge_mae,naive_mae,seasonal_mae,rmse_ridge,fixed_coverage,rolling_coverage,fixed_width,rolling_width,fixed_score,rolling_score"
    )
    results = {}
    for path in files:
        r = evaluate(path.read_bytes())
        for name, m in zip(r["names"], r["metrics"]):
            print(
                path.stem,
                name,
                m["test"],
                *(f"{m[k]['mae']:.3f}" for k in ("ridge", "naive", "seasonal")),
                f"{m['ridge']['rmse']:.3f}",
                *(f"{v['coverage']:.1%}" for v in (m["fixed"], m)),
                *(
                    f"{v[key]:.3f}"
                    for key in ("width", "interval_score")
                    for v in (m["fixed"], m)
                ),
                sep=",",
            )
        results[path.stem] = r
    print()
    print("dataset,method,flags,tp,fp,fn,tn,precision,recall")
    for name, r in results.items():
        for method, field, metric in [
            ("residual", "residual_flag", "residual_detection"),
            ("combined", "flag", "detection"),
        ]:
            d = r[metric]
            count = sum(bool(p[field]) for p in r["points"])
            print(
                name,
                method,
                count,
                *(
                    [
                        d["tp"],
                        d["fp"],
                        d["fn"],
                        d["tn"],
                        f"{d['precision']:.1%}",
                        f"{d['recall']:.1%}",
                    ]
                    if d
                    else [""] * 6
                ),
                sep=",",
            )
    print()
    print("dataset,method,mean_absolute_coverage_gap_pp")
    for name in [*results, "all"]:
        sensors = [
            m for k, r in results.items() if name in ("all", k) for m in r["metrics"]
        ]
        for method in ("fixed", "rolling"):
            gap = sum(
                abs((m["fixed"] if method == "fixed" else m)["coverage"] * 100 - 90)
                for m in sensors
            )
            print(name, method, f"{gap / len(sensors):.2f}", sep=",")


def replicate():
    """Check sensitivity to fresh noise draws without changing the bundled CSVs."""
    print()
    print(
        "dataset_10_seeds,method,tp,fp,fn,precision,recall,mean_absolute_coverage_gap_pp"
    )
    with TemporaryDirectory() as folder:
        for scenario in ("pump", "drift"):
            reports = []
            for seed in range(1000, 1010):
                plant(scenario == "drift", seed=seed, directory=Path(folder))
                reports.append(
                    evaluate((Path(folder) / (scenario + ".csv")).read_bytes())
                )
            for method, key in [
                ("fixed", "residual_detection"),
                ("rolling", "detection"),
            ]:
                tp, fp, fn = (
                    sum(r[key][k] for r in reports) for k in ("tp", "fp", "fn")
                )
                gaps = [
                    abs(100 * (m["fixed"] if method == "fixed" else m)["coverage"] - 90)
                    for r in reports
                    for m in r["metrics"]
                ]
                print(
                    scenario,
                    method,
                    tp,
                    fp,
                    fn,
                    f"{tp / (tp + fp):.1%}",
                    f"{tp / (tp + fn):.1%}",
                    f"{sum(gaps) / len(gaps):.2f}",
                    sep=",",
                )


if __name__ == "__main__":
    compare()
    replicate()
