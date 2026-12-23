"""Data cleaning pipeline for Zippto Night Owl.

Usage:
    python clean.py <data_dir> <out_dir>
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd


LAUNCH_TS = pd.Timestamp("2026-09-28 00:00:00")
DATASET_START = pd.Timestamp("2026-08-03 00:00:00")

CITY_MAP = {
    "bombay": "Mumbai",
    "mumbai": "Mumbai",
    "bangalore": "Bengaluru",
    "blr": "Bengaluru",
    "bengaluru": "Bengaluru",
    "gurgaon": "Gurugram",
    "gurugram": "Gurugram",
    "hyd": "Hyderabad",
    "hyderabad": "Hyderabad",
}


def assign_hour_band(hour: pd.Series) -> pd.Series:
    bands = pd.Series("Evening 18-24", index=hour.index, dtype="object")
    bands = bands.mask(hour < 4, "Night 00-04")
    bands = bands.mask((hour >= 4) & (hour < 10), "Early 04-10")
    bands = bands.mask((hour >= 10) & (hour < 18), "Midday 10-18")
    return bands


def clean_dataset(data_dir: Path, out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)

    raw_orders = pd.read_csv(
        data_dir / "orders.csv",
        dtype={
            "order_id": str,
            "customer_id": str,
            "store_id": str,
            "rider_id": str,
            "city": str,
            "created_at": str,
            "source_system": str,
            "status": str,
            "promo_code": str,
        },
    )
    stores = pd.read_csv(data_dir / "stores.csv", dtype={"store_id": str, "city": str})
    rider_costs = pd.read_csv(data_dir / "cost_rider_by_hour.csv")
    experiment = pd.read_csv(
        data_dir / "experiment_assignment.csv",
        dtype={"customer_id": str, "experiment_group": str},
    )
    with open(data_dir / "cost_sheet.json", "r", encoding="utf-8") as f:
        costs = json.load(f)

    raw_rows = int(len(raw_orders))
    plain_full_row_dups = int(raw_orders.duplicated().sum())
    order_id_dups_raw = int(raw_orders["order_id"].duplicated().sum())

    # Step 1: Convert legacy_pos UTC timestamps (ending with Z) to IST (+5h30m)
    is_utc = raw_orders["source_system"] == "legacy_pos"
    ends_with_z = raw_orders["created_at"].str.endswith("Z")
    utc_row_count = int(is_utc.sum())
    utc_z_mismatch = int((is_utc != ends_with_z).sum())
    if utc_z_mismatch != 0:
        raise ValueError(f"Found {utc_z_mismatch} rows where source_system='legacy_pos' != endswith('Z')")

    df = raw_orders.copy()
    ts_ist = pd.Series(pd.NaT, index=df.index, dtype="datetime64[us]")
    ts_ist.loc[is_utc] = (
        pd.to_datetime(df.loc[is_utc, "created_at"].str.rstrip("Z"), format="%Y-%m-%dT%H:%M:%S")
        + pd.Timedelta(hours=5, minutes=30)
    )
    ts_ist.loc[~is_utc] = pd.to_datetime(df.loc[~is_utc, "created_at"], format="%Y-%m-%d %H:%M:%S")
    if ts_ist.isna().any():
        raise ValueError(f"Failed to parse {int(ts_ist.isna().sum())} timestamps")
    df["created_at_ist"] = ts_ist

    # Check how many rows cross midnight or change night/day classification due to UTC->IST
    raw_hour = pd.to_datetime(
        df["created_at"].str.replace("T", " ", regex=False).str.rstrip("Z"),
        format="%Y-%m-%d %H:%M:%S",
    ).dt.hour
    utc_night_flipped = int(((raw_hour < 4) != (df["created_at_ist"].dt.hour < 4)).sum())

    # Step 2: Standardise city spellings and trim whitespace
    raw_cities = sorted(df["city"].dropna().unique().tolist())
    df["city_raw"] = df["city"]
    df["city"] = df["city"].str.strip().str.lower().map(CITY_MAP)
    unmapped_cities = int(df["city"].isna().sum())
    if unmapped_cities != 0:
        bad = sorted(df.loc[df["city"].isna(), "city_raw"].dropna().unique().tolist())
        raise ValueError(f"Unmapped cities found ({unmapped_cities} rows): {bad}")
    city_spelling_changed = int((df["city_raw"] != df["city"]).sum())

    # Step 3: Deduplicate by order_id AFTER converting to IST and cleaning cities
    rows_before_dedup = int(len(df))
    dup_subset = df[df.duplicated(subset=["order_id"], keep=False)]
    dup_ist_conflicts = int((dup_subset.groupby("order_id")["created_at_ist"].nunique() > 1).sum())
    dup_city_conflicts = int((dup_subset.groupby("order_id")["city"].nunique() > 1).sum())
    dup_gmv_conflicts = int((dup_subset.groupby("order_id")["gmv"].nunique() > 1).sum())
    if dup_ist_conflicts or dup_city_conflicts or dup_gmv_conflicts:
        raise ValueError(
            f"Conflicting duplicate order_ids after cleaning: "
            f"ist={dup_ist_conflicts}, city={dup_city_conflicts}, gmv={dup_gmv_conflicts}"
        )

    dup_order_ids_refund = int(df.loc[df["status"] == "REFUNDED", "order_id"].duplicated().sum())
    dup_order_ids_non_refund = int(df.loc[df["status"] != "REFUNDED", "order_id"].duplicated().sum())

    df = df.drop_duplicates(subset=["order_id"], keep="first").copy()
    rows_after_dedup = int(len(df))
    dups_removed = rows_before_dedup - rows_after_dedup

    # Step 4: Remove test orders (is_test == True or customer_id == 'C_TEST_QA')
    rows_before_test = int(len(df))
    is_test_mask = df["is_test"].astype(bool) | (df["customer_id"] == "C_TEST_QA")
    test_removed = int(is_test_mask.sum())
    test_status_breakdown = {k: int(v) for k, v in df.loc[is_test_mask, "status"].value_counts().items()}
    df = df.loc[~is_test_mask].copy()
    rows_after_test = int(len(df))

    # Step 5: Separate refund rows (status == 'REFUNDED' / order_id ending '-R'), link to original order
    rows_before_refund = int(len(df))
    is_refund_row = (df["status"] == "REFUNDED") | df["order_id"].str.endswith("-R")
    refund_flag_mismatch = int(((df["status"] == "REFUNDED") != df["order_id"].str.endswith("-R")).sum())
    if refund_flag_mismatch != 0:
        raise ValueError(f"Mismatch between status=='REFUNDED' and '-R' suffix on {refund_flag_mismatch} rows")

    refunds = df.loc[is_refund_row].copy()
    orders_non_refund = df.loc[~is_refund_row].copy()
    refunds["orig_order_id"] = refunds["order_id"].str.slice(0, -2)
    refunds["refund_amount"] = -refunds["gmv"]

    # Verify every refund maps to an order and inspect timestamp offset
    orig_lookup = orders_non_refund.set_index("order_id")[["created_at_ist", "status"]]
    refunds["orig_ts_ist"] = refunds["orig_order_id"].map(orig_lookup["created_at_ist"])
    refunds["orig_status"] = refunds["orig_order_id"].map(orig_lookup["status"])
    unmatched_refunds = int(refunds["orig_ts_ist"].isna().sum())
    if unmatched_refunds != 0:
        raise ValueError(f"Found {unmatched_refunds} refund rows with no matching original order")

    refund_offsets = (refunds["created_at_ist"] - refunds["orig_ts_ist"]).dt.total_seconds().div(3600)
    refund_on_cancelled = int((refunds["orig_status"] == "CANCELLED").sum())

    # Naive refund night-rate error check (for audit / AI judgment documentation)
    refund_sl_own = refunds.loc[refunds["created_at_ist"] >= LAUNCH_TS].copy()
    naive_night_refund_gmv = float(refund_sl_own.loc[refund_sl_own["created_at_ist"].dt.hour < 4, "refund_amount"].sum())
    naive_day_refund_gmv = float(refund_sl_own.loc[refund_sl_own["created_at_ist"].dt.hour >= 4, "refund_amount"].sum())
    refund_rows_shifted_day_to_night = int(
        ((refund_sl_own["orig_ts_ist"].dt.hour >= 4) & (refund_sl_own["created_at_ist"].dt.hour < 4)).sum()
    )

    refund_agg = (
        refunds.groupby("orig_order_id", as_index=False)["refund_amount"]
        .sum()
        .rename(columns={"orig_order_id": "order_id"})
    )
    refund_count_agg = (
        refunds.groupby("orig_order_id", as_index=False)
        .size()
        .rename(columns={"orig_order_id": "order_id", "size": "refund_row_count"})
    )
    orders_non_refund = orders_non_refund.merge(refund_agg, on="order_id", how="left")
    orders_non_refund = orders_non_refund.merge(refund_count_agg, on="order_id", how="left")
    orders_non_refund["refund_amount"] = orders_non_refund["refund_amount"].fillna(0.0)
    orders_non_refund["refund_row_count"] = orders_non_refund["refund_row_count"].fillna(0).astype(int)
    orders_non_refund["is_refunded"] = orders_non_refund["refund_amount"] > 0

    rows_after_refund = int(len(orders_non_refund))
    refund_rows_separated = rows_before_refund - rows_after_refund

    # Step 6: Exclude cancelled orders; keep delivered only
    rows_before_cancel = int(len(orders_non_refund))
    cancelled_mask = orders_non_refund["status"] == "CANCELLED"
    cancelled_removed = int(cancelled_mask.sum())
    other_status = int((~orders_non_refund["status"].isin(["DELIVERED", "CANCELLED"])).sum())
    if other_status != 0:
        raise ValueError(f"Unexpected order statuses found: {other_status}")

    delivered = orders_non_refund.loc[orders_non_refund["status"] == "DELIVERED"].copy()
    rows_after_cancel = int(len(delivered))

    # Derive analytical fields
    delivered["order_date"] = delivered["created_at_ist"].dt.strftime("%Y-%m-%d")
    delivered["hour"] = delivered["created_at_ist"].dt.hour.astype(int)
    delivered["is_night"] = delivered["hour"] < 4
    delivered["band"] = delivered["is_night"].map({True: "Night", False: "Day"})
    delivered["hour_band"] = assign_hour_band(delivered["hour"])
    delivered["since_launch"] = delivered["created_at_ist"] >= LAUNCH_TS
    delivered["week"] = ((delivered["created_at_ist"].dt.normalize() - DATASET_START).dt.days // 7 + 1).astype(int)
    delivered["net_gmv"] = delivered["gmv"] - delivered["refund_amount"]
    delivered["on_time"] = delivered["delivered_minutes"] <= delivered["promised_minutes"]

    # Join dimensions & unit economics
    stores_slim = stores[["store_id", "night_enabled"]].copy()
    stores_slim["night_enabled"] = stores_slim["night_enabled"].astype(bool)
    delivered = delivered.merge(stores_slim, on="store_id", how="left")
    delivered = delivered.merge(
        rider_costs[["hour", "rider_cost_per_order"]].rename(columns={"rider_cost_per_order": "rider_cost"}),
        on="hour",
        how="left",
    )
    delivered = delivered.merge(
        experiment[["customer_id", "experiment_group"]],
        on="customer_id",
        how="left",
    )

    if delivered["night_enabled"].isna().any():
        raise ValueError("Some orders have store_id missing from stores.csv")
    if delivered["rider_cost"].isna().any():
        raise ValueError("Some orders have missing rider_cost")
    if delivered["experiment_group"].isna().any():
        raise ValueError("Some orders have customer_id missing from experiment_assignment.csv")

    gm_rate = float(costs["gross_margin_on_goods"])
    pkg_cost = float(costs["packaging_cost_per_order"])
    night_store_rate = float(costs["night_store_cost_per_store_per_night_inr"])

    delivered["packaging_cost"] = pkg_cost
    delivered["net_revenue"] = gm_rate * (delivered["gmv"] - delivered["discount"]) + delivered["delivery_fee"]

    # Build full Cartesian store-nights table since launch (including zero-order store-nights!)
    sl_dates = sorted(delivered.loc[delivered["since_launch"], "order_date"].unique().tolist())
    night_stores = stores.loc[stores["night_enabled"].astype(bool), ["store_id", "city"]].copy()
    store_nights_grid = (
        night_stores.assign(_k=1)
        .merge(pd.DataFrame({"order_date": sl_dates, "_k": 1}), on="_k")
        .drop(columns="_k")
    )
    observed_counts = (
        delivered.loc[delivered["since_launch"] & delivered["is_night"]]
        .groupby(["store_id", "order_date"], as_index=False)
        .size()
        .rename(columns={"size": "night_order_count"})
    )
    store_nights = store_nights_grid.merge(observed_counts, on=["store_id", "order_date"], how="left")
    store_nights["night_order_count"] = store_nights["night_order_count"].fillna(0).astype(int)
    store_nights["night_store_cost"] = night_store_rate
    store_nights["cost_per_order"] = store_nights.apply(
        lambda r: night_store_rate / r["night_order_count"] if r["night_order_count"] > 0 else float("nan"),
        axis=1,
    )
    zero_order_store_nights = int((store_nights["night_order_count"] == 0).sum())

    # Spread night store cost over that store-night's orders
    sc_lookup = store_nights[["store_id", "order_date", "cost_per_order"]].rename(
        columns={"cost_per_order": "night_store_cost_alloc"}
    )
    delivered = delivered.merge(sc_lookup, on=["store_id", "order_date"], how="left")
    delivered["store_cost"] = 0.0
    night_sl_mask = delivered["since_launch"] & delivered["is_night"] & delivered["night_enabled"]
    delivered.loc[night_sl_mask, "store_cost"] = delivered.loc[night_sl_mask, "night_store_cost_alloc"].fillna(0.0)
    delivered = delivered.drop(columns=["night_store_cost_alloc"])

    delivered["margin_before_store_cost"] = (
        delivered["net_revenue"] - delivered["rider_cost"] - delivered["packaging_cost"]
    )
    delivered["margin"] = delivered["margin_before_store_cost"] - delivered["store_cost"]

    # Validate night orders only occur at night-enabled stores since launch
    night_non_enabled = int((delivered["since_launch"] & delivered["is_night"] & ~delivered["night_enabled"]).sum())
    if night_non_enabled != 0:
        raise ValueError(f"Found {night_non_enabled} night orders at non-night-enabled stores")

    # Compute naive vs clean night refund rate for logging
    sl_night = delivered.loc[delivered["since_launch"] & delivered["is_night"]]
    sl_day = delivered.loc[delivered["since_launch"] & ~delivered["is_night"]]
    clean_night_refund_pct = round(100.0 * sl_night["refund_amount"].sum() / sl_night["gmv"].sum(), 4)
    clean_day_refund_pct = round(100.0 * sl_day["refund_amount"].sum() / sl_day["gmv"].sum(), 4)
    naive_night_refund_pct = round(100.0 * naive_night_refund_gmv / sl_night["gmv"].sum(), 4)
    naive_day_refund_pct = round(100.0 * naive_day_refund_gmv / sl_day["gmv"].sum(), 4)

    # Save cleaned outputs
    save_cols = [
        "order_id",
        "customer_id",
        "store_id",
        "rider_id",
        "city",
        "created_at_ist",
        "source_system",
        "status",
        "gmv",
        "discount",
        "delivery_fee",
        "promo_code",
        "promised_minutes",
        "delivered_minutes",
        "on_time",
        "refund_amount",
        "refund_row_count",
        "is_refunded",
        "net_gmv",
        "order_date",
        "hour",
        "is_night",
        "band",
        "hour_band",
        "since_launch",
        "week",
        "night_enabled",
        "experiment_group",
        "net_revenue",
        "rider_cost",
        "packaging_cost",
        "store_cost",
        "margin_before_store_cost",
        "margin",
    ]
    delivered_out = delivered[save_cols].copy()
    delivered_out.to_csv(out_dir / "cleaned_orders.csv", index=False)
    delivered_out.loc[delivered_out["since_launch"]].to_csv(
        out_dir / "cleaned_orders_since_launch.csv", index=False
    )
    store_nights.to_csv(out_dir / "store_nights.csv", index=False)

    # Save cleaning log
    log = {
        "data_dir": str(data_dir),
        "raw_rows": raw_rows,
        "final_delivered_orders": int(len(delivered_out)),
        "since_launch_delivered_orders": int(delivered_out["since_launch"].sum()),
        "pre_launch_delivered_orders": int((~delivered_out["since_launch"]).sum()),
        "date_range_ist": {
            "min": str(delivered_out["created_at_ist"].min()),
            "max": str(delivered_out["created_at_ist"].max()),
        },
        "since_launch_date_range_ist": {
            "min": str(delivered_out.loc[delivered_out["since_launch"], "created_at_ist"].min()),
            "max": str(delivered_out.loc[delivered_out["since_launch"], "created_at_ist"].max()),
        },
        "key_diagnostics": {
            "raw_utc_rows": utc_row_count,
            "utc_rows_flipping_night_day": utc_night_flipped,
            "city_raw_unique": raw_cities,
            "city_spelling_rows_fixed": city_spelling_changed,
            "plain_full_row_duplicates": plain_full_row_dups,
            "order_id_duplicates_raw": order_id_dups_raw,
            "duplicates_removed": dups_removed,
            "duplicates_removed_non_refund": dup_order_ids_non_refund,
            "duplicates_removed_refund": dup_order_ids_refund,
            "test_rows_removed": test_removed,
            "test_status_breakdown": test_status_breakdown,
            "refund_rows_separated": refund_rows_separated,
            "refund_on_cancelled_orders": refund_on_cancelled,
            "refund_timestamp_offset_hours_min": float(refund_offsets.min()),
            "refund_timestamp_offset_hours_max": float(refund_offsets.max()),
            "refund_rows_shifted_day_to_night_if_naive": refund_rows_shifted_day_to_night,
            "clean_refund_rate_night_pct": clean_night_refund_pct,
            "clean_refund_rate_day_pct": clean_day_refund_pct,
            "naive_refund_rate_night_pct": naive_night_refund_pct,
            "naive_refund_rate_day_pct": naive_day_refund_pct,
            "cancelled_orders_removed": cancelled_removed,
            "night_enabled_stores": int(len(night_stores)),
            "nights_since_launch": int(len(sl_dates)),
            "total_store_nights": int(len(store_nights)),
            "zero_order_store_nights": zero_order_store_nights,
            "total_night_store_cost_inr": float(store_nights["night_store_cost"].sum()),
        },
        "steps": [
            {
                "step": 1,
                "issue": "Mixed UTC & IST timestamps (legacy_pos ends with 'Z')",
                "rows_affected": utc_row_count,
                "fix": "Add +5h30m to all source_system='legacy_pos' timestamps; keep app timestamps in IST.",
                "rows_before": raw_rows,
                "rows_after": raw_rows,
            },
            {
                "step": 2,
                "issue": "Inconsistent city spellings & trailing spaces",
                "rows_affected": city_spelling_changed,
                "fix": "Trim whitespace, lowercase, and map aliases (bombay->Mumbai, bangalore/blr->Bengaluru, gurgaon->Gurugram, hyd->Hyderabad).",
                "rows_before": raw_rows,
                "rows_after": raw_rows,
            },
            {
                "step": 3,
                "issue": "Duplicate order_id rows across systems (plain full-row check finds only 1,133)",
                "rows_affected": dups_removed,
                "fix": "After IST conversion and city standardisation, deduplicate on order_id keeping first row (3,579 order + 123 refund duplicates).",
                "rows_before": rows_before_dedup,
                "rows_after": rows_after_dedup,
            },
            {
                "step": 4,
                "issue": "QA / test orders (is_test=True or customer_id='C_TEST_QA')",
                "rows_affected": test_removed,
                "fix": "Remove all test orders (870 delivered, 30 cancelled).",
                "rows_before": rows_before_test,
                "rows_after": rows_after_test,
            },
            {
                "step": 5,
                "issue": "Separate negative refund rows (order_id '-R', status='REFUNDED', stamped +6h later)",
                "rows_affected": refund_rows_separated,
                "fix": "Strip '-R', link refund (-gmv) to original order, inherit original order's IST timestamp & night/day flag; never count as orders.",
                "rows_before": rows_before_refund,
                "rows_after": rows_after_refund,
            },
            {
                "step": 6,
                "issue": "Cancelled orders",
                "rows_affected": cancelled_removed,
                "fix": "Exclude status='CANCELLED'; retain DELIVERED orders only.",
                "rows_before": rows_before_cancel,
                "rows_after": rows_after_cancel,
            },
        ],
    }

    with open(out_dir / "cleaning_log.json", "w", encoding="utf-8") as f:
        json.dump(log, f, indent=2)

    return log


def main() -> None:
    if len(sys.argv) >= 3:
        data_dir = Path(sys.argv[1])
        out_dir = Path(sys.argv[2])
    else:
        data_dir = Path(r"F:\zippto-data")
        out_dir = Path("out")

    log = clean_dataset(data_dir, out_dir)
    print(f"Cleaned {log['raw_rows']:,} raw rows -> {log['final_delivered_orders']:,} delivered orders")
    print(f"Since launch (2026-09-28+): {log['since_launch_delivered_orders']:,} delivered orders")
    print(f"Saved outputs to: {out_dir.resolve()}")
    for step in log["steps"]:
        print(
            f"  Step {step['step']}: {step['issue']} | affected={step['rows_affected']:,} | "
            f"{step['rows_before']:,} -> {step['rows_after']:,}"
        )


if __name__ == "__main__":
    main()
