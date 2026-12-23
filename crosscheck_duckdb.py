"""Execute crosscheck.sql in DuckDB directly on raw CSVs and verify against pandas outputs."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import duckdb


def main() -> None:
    data_dir = Path(sys.argv[1]) if len(sys.argv) >= 2 else Path(r"F:\zippto-data")
    out_dir = Path("out")

    sql_template = Path("crosscheck.sql").read_text(encoding="utf-8")
    sql = sql_template.replace("{{DATA_DIR}}", str(data_dir).replace("\\", "/"))

    con = duckdb.connect(":memory:")
    rel = con.execute(sql)
    cols = [d[0] for d in rel.description]
    row = rel.fetchone()
    duck = dict(zip(cols, row))

    with open(out_dir / "answers.json", "r", encoding="utf-8") as f:
        ans = {a["id"]: a["value"] for a in json.load(f)["answers"]}
    with open(out_dir / "cleaning_log.json", "r", encoding="utf-8") as f:
        clog = json.load(f)

    net_gmv_map = {r["city"]: r["net_gmv"] for r in ans[2]}

    checks = [
        ("delivered_orders", ans[1], duck["delivered_orders"], 0.0),
        ("raw_utc_rows", clog["key_diagnostics"]["raw_utc_rows"], duck["raw_utc_rows"], 0.0),
        ("duplicates_removed", ans[10], duck["duplicates_removed"], 0.0),
        ("night_share_pct", ans[3]["night_share_pct"], duck["night_share_pct"], 0.001),
        ("aov_night", ans[4]["night"], duck["aov_night"], 0.01),
        ("aov_day", ans[4]["day"], duck["aov_day"], 0.01),
        ("on_time_night_pct", ans[5]["night_pct"], duck["on_time_night_pct"], 0.001),
        ("on_time_day_pct", ans[5]["day_pct"], duck["on_time_day_pct"], 0.001),
        ("margin_night", ans[6]["night"], duck["margin_night"], 0.01),
        ("margin_day", ans[6]["day"], duck["margin_day"], 0.01),
        ("night_margin_hyderabad", ans[7]["all_cities_night"]["Hyderabad"], duck["night_margin_hyderabad"], 0.01),
        ("night_margin_gurugram", ans[7]["all_cities_night"]["Gurugram"], duck["night_margin_gurugram"], 0.01),
        ("night_margin_mumbai", ans[7]["all_cities_night"]["Mumbai"], duck["night_margin_mumbai"], 0.01),
        ("night_margin_bengaluru", ans[7]["all_cities_night"]["Bengaluru"], duck["night_margin_bengaluru"], 0.01),
        ("night_repeat_rate_pct", ans[8]["repeat_rate_pct"], duck["night_repeat_rate_pct"], 0.001),
        ("refund_rate_night_pct", ans[9]["night_pct"], duck["refund_rate_night_pct"], 0.001),
        ("refund_rate_day_pct", ans[9]["day_pct"], duck["refund_rate_day_pct"], 0.001),
        ("net_gmv_bengaluru", net_gmv_map["Bengaluru"], duck["net_gmv_bengaluru"], 0.02),
        ("net_gmv_mumbai", net_gmv_map["Mumbai"], duck["net_gmv_mumbai"], 0.02),
        ("net_gmv_gurugram", net_gmv_map["Gurugram"], duck["net_gmv_gurugram"], 0.02),
        ("net_gmv_hyderabad", net_gmv_map["Hyderabad"], duck["net_gmv_hyderabad"], 0.02),
        ("exp_free_per_user", ans[12]["free_delivery_per_user"], duck["exp_free_per_user"], 0.0001),
        ("exp_control_per_user", ans[12]["control_per_user"], duck["exp_control_per_user"], 0.0001),
        ("exp_lift_pct", ans[12]["lift_pct"], duck["exp_lift_pct"], 0.01),
    ]

    all_ok = True
    results = []
    print(f"{'Metric':<26} {'Pandas':>15} {'DuckDB':>15} {'Diff':>12} {'Status':>8}")
    print("-" * 80)
    for name, pv, dv, tol in checks:
        diff = float(dv) - float(pv)
        ok = abs(diff) <= tol
        if not ok:
            all_ok = False
        status = "MATCH" if ok else "FAIL"
        print(f"{name:<26} {float(pv):>15.4f} {float(dv):>15.4f} {diff:>12.6f} {status:>8}")
        results.append({"metric": name, "pandas": float(pv), "duckdb": float(dv), "diff": diff, "tol": tol, "ok": ok})

    with open(out_dir / "crosscheck.json", "w", encoding="utf-8") as f:
        json.dump({"all_ok": all_ok, "checks": results}, f, indent=2)

    if not all_ok:
        print("CROSS-CHECK FAILED!", file=sys.stderr)
        sys.exit(1)
    print("\nALL 24 DUCKDB CROSS-CHECKS MATCHED!")


if __name__ == "__main__":
    main()
