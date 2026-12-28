"""Print the same held-out metrics the dashboard computes for each example."""

from pathlib import Path

from engine import evaluate

if __name__ == "__main__":
    files = sorted((Path(__file__).parent / "data").glob("*.csv"))
    print("dataset,sensor,n,ridge_mae,naive_mae,seasonal_mae,rmse_ridge,coverage")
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
                f"{m['coverage']:.1%}",
                sep=",",
            )
        if r["detection"]:
            results[path.stem] = r["detection"]
    print()
    print("dataset,tp,fp,fn,tn,precision,recall")
    for name, d in results.items():
        print(
            name,
            d["tp"],
            d["fp"],
            d["fn"],
            d["tn"],
            f"{d['precision']:.1%}",
            f"{d['recall']:.1%}",
            sep=",",
        )
