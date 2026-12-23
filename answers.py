"""Compute the 12 business answers and unit-economics margin build-ups.

Outputs:
    out/answers.json
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd


HOUR_BAND_ORDER = ["Night 00-04", "Early 04-10", "Midday 10-18", "Evening 18-24"]
CITY_ORDER = ["Bengaluru", "Mumbai", "Gurugram", "Hyderabad"]


def build_margin_summary(df: pd.DataFrame, group_cols: list[str], total_store_cost_map: dict | None = None) -> list[dict]:
    rows = []
    grouped = df.groupby(group_cols, as_index=False, dropna=False)
    for keys, g in grouped:
        if not isinstance(keys, tuple):
            keys = (keys,)
        key_dict = dict(zip(group_cols, keys))
        n = int(len(g))
        if total_store_cost_map is not None:
            sc_total = float(total_store_cost_map.get(keys if len(keys) > 1 else keys[0], 0.0))
        else:
            sc_total = float(g["store_cost"].sum())

        gmv_sum = float(g["gmv"].sum())
        ref_sum = float(g["refund_amount"].sum())
        disc_sum = float(g["discount"].sum())
        dfee_sum = float(g["delivery_fee"].sum())
        rev_sum = float(g["net_revenue"].sum())
        rider_sum = float(g["rider_cost"].sum())
        pkg_sum = float(g["packaging_cost"].sum())
        margin_total = rev_sum - rider_sum - pkg_sum - sc_total

        rec = {
            **key_dict,
            "orders": n,
            "gmv_total": round(gmv_sum, 2),
            "refund_total": round(ref_sum, 2),
            "net_gmv_total": round(gmv_sum - ref_sum, 2),
            "refund_rate_pct": round(100.0 * ref_sum / gmv_sum, 4) if gmv_sum else 0.0,
            "on_time_pct": round(100.0 * float(g["on_time"].mean()), 4) if n else 0.0,
            "total_store_cost": round(sc_total, 2),
            "total_margin": round(margin_total, 2),
            "gmv_per_order": round(gmv_sum / n, 4),
            "discount_per_order": round(disc_sum / n, 4),
            "delivery_fee_per_order": round(dfee_sum / n, 4),
            "net_revenue_per_order": round(rev_sum / n, 4),
            "rider_cost_per_order": round(rider_sum / n, 4),
            "packaging_cost_per_order": round(pkg_sum / n, 4),
            "store_cost_per_order": round(sc_total / n, 4),
            "margin_before_store_cost_per_order": round((rev_sum - rider_sum - pkg_sum) / n, 4),
            "margin_per_order": round(margin_total / n, 4),
        }
        rows.append(rec)
    return rows


def main() -> None:
    out_dir = Path("out")
    data_dir = Path(r"F:\zippto-data")

    delivered = pd.read_csv(out_dir / "cleaned_orders.csv", parse_dates=["created_at_ist"])
    store_nights = pd.read_csv(out_dir / "store_nights.csv")
    experiment = pd.read_csv(data_dir / "experiment_assignment.csv")
    with open(out_dir / "cleaning_log.json", "r", encoding="utf-8") as f:
        clog = json.load(f)

    sl = delivered.loc[delivered["since_launch"]].copy()
    sl_night = sl.loc[sl["is_night"]].copy()
    sl_day = sl.loc[~sl["is_night"]].copy()

    # Store cost totals (including zero-order store-nights!)
    total_night_store_cost = float(store_nights["night_store_cost"].sum())
    city_night_store_cost = store_nights.groupby("city")["night_store_cost"].sum().to_dict()

    # Q1: Delivered orders (all 16 weeks)
    q1_val = int(len(delivered))

    # Q2: Net GMV by city since launch, ranked
    net_gmv_city = (
        sl.groupby("city", as_index=False)
        .agg(gmv=("gmv", "sum"), refund=("refund_amount", "sum"), orders=("order_id", "count"))
    )
    net_gmv_city["net_gmv"] = (net_gmv_city["gmv"] - net_gmv_city["refund"]).round(2)
    net_gmv_city = net_gmv_city.sort_values("net_gmv", ascending=False).reset_index(drop=True)
    net_gmv_city["rank"] = net_gmv_city.index + 1
    q2_list = [
        {
            "rank": int(r["rank"]),
            "city": r["city"],
            "orders": int(r["orders"]),
            "gmv": round(float(r["gmv"]), 2),
            "refund": round(float(r["refund"]), 2),
            "net_gmv": round(float(r["net_gmv"]), 2),
        }
        for _, r in net_gmv_city.iterrows()
    ]

    # Q3: Night share of orders since launch (%)
    night_orders = int(len(sl_night))
    day_orders = int(len(sl_day))
    total_sl_orders = int(len(sl))
    q3_pct = round(100.0 * night_orders / total_sl_orders, 2)

    # Q4: AOV (GMV) night vs day since launch
    aov_night = round(float(sl_night["gmv"].mean()), 2)
    aov_day = round(float(sl_day["gmv"].mean()), 2)

    # Q5: On-time % night vs day since launch
    ontime_night = round(100.0 * float(sl_night["on_time"].mean()), 2)
    ontime_day = round(100.0 * float(sl_day["on_time"].mean()), 2)

    # Q6: Contribution margin per order night vs day since launch (incl. zero-order store-nights)
    night_margin_total = (
        float(sl_night["net_revenue"].sum())
        - float(sl_night["rider_cost"].sum())
        - float(sl_night["packaging_cost"].sum())
        - total_night_store_cost
    )
    day_margin_total = (
        float(sl_day["net_revenue"].sum())
        - float(sl_day["rider_cost"].sum())
        - float(sl_day["packaging_cost"].sum())
    )
    margin_night = round(night_margin_total / night_orders, 2)
    margin_day = round(day_margin_total / day_orders, 2)

    # Q7: City with most negative contribution margin per night order
    city_night_map = {(c, "Night"): v for c, v in city_night_store_cost.items()}
    city_band_margin = build_margin_summary(sl, ["city", "band"], total_store_cost_map=city_night_map)
    night_by_city = sorted(
        [r for r in city_band_margin if r["band"] == "Night"],
        key=lambda x: x["margin_per_order"],
    )
    worst_city = night_by_city[0]

    # Q8: Night repeat rate (customers with >=2 night orders / customers with >=1 night order since launch)
    night_cust_counts = sl_night.groupby("customer_id").size()
    night_unique_cust = int(len(night_cust_counts))
    night_repeat_cust = int((night_cust_counts >= 2).sum())
    repeat_rate_pct = round(100.0 * night_repeat_cust / night_unique_cust, 2)

    # Q9: Refund rate (refunded GMV as % of GMV) night vs day since launch
    refund_rate_night = round(100.0 * float(sl_night["refund_amount"].sum()) / float(sl_night["gmv"].sum()), 2)
    refund_rate_day = round(100.0 * float(sl_day["refund_amount"].sum()) / float(sl_day["gmv"].sum()), 2)

    # Q10: Duplicate order rows removed
    dups_removed = int(clog["key_diagnostics"]["duplicates_removed"])

    # Q11: Raw rows stamped in UTC
    raw_utc_rows = int(clog["key_diagnostics"]["raw_utc_rows"])

    # Q12: Experiment night orders per assigned user (free_delivery vs control) and % lift
    exp_users = experiment.groupby("experiment_group")["customer_id"].nunique().to_dict()
    exp_night_orders = sl_night.groupby("experiment_group")["order_id"].count().to_dict()
    free_users = int(exp_users["free_delivery"])
    ctrl_users = int(exp_users["control"])
    free_n_ord = int(exp_night_orders["free_delivery"])
    ctrl_n_ord = int(exp_night_orders["control"])
    free_rate = free_n_ord / free_users
    ctrl_rate = ctrl_n_ord / ctrl_users
    lift_pct = (free_rate / ctrl_rate - 1.0) * 100.0

    # Margin build-ups
    day_night_summary = build_margin_summary(
        sl, ["band"], total_store_cost_map={"Night": total_night_store_cost, "Day": 0.0}
    )
    day_night_summary.sort(key=lambda r: 0 if r["band"] == "Night" else 1)

    hour_band_summary = build_margin_summary(
        sl, ["hour_band"], total_store_cost_map={"Night 00-04": total_night_store_cost}
    )
    hour_band_summary.sort(key=lambda r: HOUR_BAND_ORDER.index(r["hour_band"]))

    city_hour_band_map = {(c, "Night 00-04"): v for c, v in city_night_store_cost.items()}
    city_hour_band_summary = build_margin_summary(
        sl, ["city", "hour_band"], total_store_cost_map=city_hour_band_map
    )
    city_hour_band_summary.sort(
        key=lambda r: (CITY_ORDER.index(r["city"]), HOUR_BAND_ORDER.index(r["hour_band"]))
    )

    city_overall_summary = build_margin_summary(
        sl, ["city"], total_store_cost_map=city_night_store_cost
    )
    city_overall_summary.sort(key=lambda r: CITY_ORDER.index(r["city"]))

    city_band_margin.sort(
        key=lambda r: (CITY_ORDER.index(r["city"]), 0 if r["band"] == "Night" else 1)
    )

    answers = [
        {
            "id": 1,
            "question": "Delivered orders after cleaning (all 16 weeks)",
            "answer": f"{q1_val:,}",
            "value": q1_val,
            "query": "SELECT COUNT(*) FROM clean_orders WHERE status = 'DELIVERED'",
        },
        {
            "id": 2,
            "question": "Net GMV (GMV minus refunds) by city since launch, ranked",
            "answer": "; ".join(f"{r['rank']}. {r['city']}: Rs {r['net_gmv']:,.2f}" for r in q2_list),
            "value": q2_list,
            "query": "SELECT city, ROUND(SUM(gmv - refund_amount), 2) AS net_gmv FROM clean_orders WHERE since_launch GROUP BY city ORDER BY net_gmv DESC",
        },
        {
            "id": 3,
            "question": "Share of orders since launch that are night orders (%)",
            "answer": f"{q3_pct:.2f}% ({night_orders:,} / {total_sl_orders:,})",
            "value": {"night_share_pct": round(100.0 * night_orders / total_sl_orders, 4), "night_orders": night_orders, "total_orders": total_sl_orders},
            "query": "SELECT 100.0 * SUM(CASE WHEN is_night THEN 1 ELSE 0 END) / COUNT(*) AS night_share_pct FROM clean_orders WHERE since_launch",
        },
        {
            "id": 4,
            "question": "Average order value (GMV) of night and day orders since launch",
            "answer": f"Night: Rs {aov_night:.2f} | Day: Rs {aov_day:.2f}",
            "value": {"night": round(float(sl_night["gmv"].mean()), 4), "day": round(float(sl_day["gmv"].mean()), 4)},
            "query": "SELECT band, ROUND(AVG(gmv), 2) AS aov FROM clean_orders WHERE since_launch GROUP BY band",
        },
        {
            "id": 5,
            "question": "On-time % (delivered <= promised minutes) for night and day since launch",
            "answer": f"Night: {ontime_night:.2f}% | Day: {ontime_day:.2f}%",
            "value": {"night_pct": round(100.0 * float(sl_night["on_time"].mean()), 4), "day_pct": round(100.0 * float(sl_day["on_time"].mean()), 4)},
            "query": "SELECT band, ROUND(100.0 * AVG(CASE WHEN delivered_minutes <= promised_minutes THEN 1.0 ELSE 0.0 END), 2) AS on_time_pct FROM clean_orders WHERE since_launch GROUP BY band",
        },
        {
            "id": 6,
            "question": "Contribution margin per order for night and day since launch",
            "answer": f"Night: Rs {margin_night:.2f} | Day: Rs +{margin_day:.2f}",
            "value": {"night": round(night_margin_total / night_orders, 4), "day": round(day_margin_total / day_orders, 4)},
            "query": "SELECT band, ROUND((SUM(net_revenue - rider_cost - packaging_cost) - COALESCE(total_store_cost, 0)) / COUNT(*), 2) AS margin_per_order FROM clean_orders_sl LEFT JOIN store_night_totals GROUP BY band",
        },
        {
            "id": 7,
            "question": "City with most negative contribution margin per night order",
            "answer": (
                f"{worst_city['city']} (Rs {worst_city['margin_per_order']:.2f}); "
                + ", ".join(f"{r['city']}: Rs {r['margin_per_order']:.2f}" for r in night_by_city)
            ),
            "value": {
                "worst_city": worst_city["city"],
                "worst_margin": worst_city["margin_per_order"],
                "all_cities_night": {r["city"]: r["margin_per_order"] for r in night_by_city},
            },
            "query": "SELECT city, ROUND((SUM(net_revenue - rider_cost - packaging_cost) - city_store_cost) / COUNT(*), 2) AS night_margin_per_order FROM clean_orders_sl WHERE is_night GROUP BY city ORDER BY night_margin_per_order ASC",
        },
        {
            "id": 8,
            "question": "Night repeat rate (% of night customers with >=2 night orders since launch)",
            "answer": f"{repeat_rate_pct:.2f}% ({night_repeat_cust:,} / {night_unique_cust:,})",
            "value": {"repeat_rate_pct": round(100.0 * night_repeat_cust / night_unique_cust, 4), "repeat_customers": night_repeat_cust, "total_night_customers": night_unique_cust},
            "query": "WITH c AS (SELECT customer_id, COUNT(*) n FROM clean_orders WHERE since_launch AND is_night GROUP BY customer_id) SELECT ROUND(100.0 * SUM(CASE WHEN n >= 2 THEN 1 ELSE 0 END) / COUNT(*), 2) FROM c",
        },
        {
            "id": 9,
            "question": "Refund rate (refunded GMV as % of GMV) for night and day since launch",
            "answer": f"Night: {refund_rate_night:.2f}% | Day: {refund_rate_day:.2f}%",
            "value": {
                "night_pct": round(100.0 * float(sl_night["refund_amount"].sum()) / float(sl_night["gmv"].sum()), 4),
                "day_pct": round(100.0 * float(sl_day["refund_amount"].sum()) / float(sl_day["gmv"].sum()), 4),
            },
            "query": "SELECT band, ROUND(100.0 * SUM(refund_amount) / SUM(gmv), 2) AS refund_rate_pct FROM clean_orders WHERE since_launch GROUP BY band",
        },
        {
            "id": 10,
            "question": "Duplicate order rows removed",
            "answer": f"{dups_removed:,} (vs 1,133 plain full-row duplicates)",
            "value": dups_removed,
            "query": "SELECT COUNT(*) - COUNT(DISTINCT order_id) AS duplicates_removed FROM raw_orders",
        },
        {
            "id": 11,
            "question": "Raw rows with timestamps stamped in UTC",
            "answer": f"{raw_utc_rows:,}",
            "value": raw_utc_rows,
            "query": "SELECT COUNT(*) FROM raw_orders WHERE source_system = 'legacy_pos' -- identical to created_at LIKE '%Z'",
        },
        {
            "id": 12,
            "question": "Experiment night orders per assigned user (free_delivery vs control) & % lift",
            "answer": f"Free: {free_rate:.4f} | Control: {ctrl_rate:.4f} | Lift: +{lift_pct:.2f}%",
            "value": {
                "free_delivery_users": free_users,
                "control_users": ctrl_users,
                "free_delivery_night_orders": free_n_ord,
                "control_night_orders": ctrl_n_ord,
                "free_delivery_per_user": round(free_rate, 6),
                "control_per_user": round(ctrl_rate, 6),
                "lift_pct": round(lift_pct, 6),
            },
            "query": "SELECT e.experiment_group, COUNT(o.order_id)::DOUBLE / COUNT(DISTINCT e.customer_id) AS night_orders_per_user FROM experiment_assignment e LEFT JOIN clean_orders o ON e.customer_id = o.customer_id AND o.since_launch AND o.is_night GROUP BY 1",
        },
    ]

    output = {
        "definitions": {
            "night": "00:00 to 03:59 IST",
            "day": "04:00 to 23:59 IST",
            "since_launch": "created_at_ist >= 2026-09-28 00:00:00 IST (weeks 9-16, 56 nights)",
            "net_revenue": "0.22 * (gmv - discount) + delivery_fee",
            "contribution_margin": "net_revenue - rider_cost - Rs 7 packaging - night store cost (Rs 2,300 per night-enabled store per night, incl. 0-order store-nights)",
        },
        "answers": answers,
        "margin_buildup": {
            "by_day_night": day_night_summary,
            "by_city_and_band": city_band_margin,
            "by_hour_band": hour_band_summary,
            "by_city_and_hour_band": city_hour_band_summary,
            "by_city_overall": city_overall_summary,
        },
    }

    with open(out_dir / "answers.json", "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2)

    print("Saved out/answers.json")
    for a in answers:
        print(f"  Q{a['id']:>2}: {a['answer']}")


if __name__ == "__main__":
    main()
