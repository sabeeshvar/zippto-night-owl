"""Prepare compact dashboard datasets from cleaned outputs.

Outputs (written to project root, alongside app.py):
    dashboard_data.csv.gz   - one row per cleaned delivered order since launch
    experiment_users.csv    - customer_id, experiment_group (all assigned users)
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd


def main() -> None:
    root = Path(__file__).resolve().parent
    out_dir = root / "out"
    data_dir = Path(r"F:\zippto-data")

    sl = pd.read_csv(out_dir / "cleaned_orders_since_launch.csv")
    exp = pd.read_csv(
        data_dir / "experiment_assignment.csv",
        dtype={"customer_id": str, "experiment_group": str},
    )

    dash = pd.DataFrame(
        {
            "order_id": sl["order_id"],
            "customer_id": sl["customer_id"],
            "city": sl["city"],
            "store": sl["store_id"],
            "week": sl["week"].astype(int),
            "hour": sl["hour"].astype(int),
            "band": sl["band"],
            "hour_band": sl["hour_band"],
            "experiment_group": sl["experiment_group"],
            "gmv": sl["gmv"].round(2),
            "refund": sl["refund_amount"].round(2),
            "net_gmv": sl["net_gmv"].round(2),
            "discount": sl["discount"].round(2),
            "delivery_fee": sl["delivery_fee"].round(2),
            "net_revenue": sl["net_revenue"].round(4),
            "rider_cost": sl["rider_cost"].round(2),
            "packaging_cost": sl["packaging_cost"].round(2),
            "store_cost": sl["store_cost"].round(6),
            "margin": sl["margin"].round(6),
            "on_time": sl["on_time"].astype(bool),
        }
    )

    dash_path = root / "dashboard_data.csv.gz"
    dash.to_csv(dash_path, index=False, compression="gzip")

    exp_users = exp[["customer_id", "experiment_group"]].copy()
    exp_path = root / "experiment_users.csv"
    exp_users.to_csv(exp_path, index=False)

    print(f"Wrote {dash_path.name}: {len(dash):,} rows, {dash_path.stat().st_size / 1e6:.2f} MB")
    print(f"Wrote {exp_path.name}: {len(exp_users):,} rows, {exp_path.stat().st_size / 1e6:.2f} MB")


if __name__ == "__main__":
    main()
