"""Free-delivery experiment analysis: randomisation, treatment effects, and novelty check.

Outputs:
    out/experiment.json
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats


LAUNCH_DATE = pd.Timestamp("2026-09-28")


def welch_test(a: np.ndarray, b: np.ndarray) -> dict:
    """Two-sample Welch's t-test for difference in means (a - b)."""
    na, nb = len(a), len(b)
    ma, mb = float(np.mean(a)), float(np.mean(b))
    va, vb = float(np.var(a, ddof=1)), float(np.var(b, ddof=1))
    diff = ma - mb
    se = float(np.sqrt(va / na + vb / nb))
    if se == 0:
        t_stat, p_val, df_w = 0.0, 1.0, na + nb - 2
        ci_low, ci_high = diff, diff
    else:
        t_stat = diff / se
        num = (va / na + vb / nb) ** 2
        den = (va / na) ** 2 / (na - 1) + (vb / nb) ** 2 / (nb - 1)
        df_w = float(num / den)
        t_crit = float(stats.t.ppf(0.975, df_w))
        p_val = float(2.0 * stats.t.sf(abs(t_stat), df_w))
        ci_low = diff - t_crit * se
        ci_high = diff + t_crit * se
    lift_pct = (diff / mb * 100.0) if mb != 0 else None
    ci_lift_low = (ci_low / mb * 100.0) if mb != 0 else None
    ci_lift_high = (ci_high / mb * 100.0) if mb != 0 else None
    return {
        "free_delivery_mean": round(ma, 6),
        "control_mean": round(mb, 6),
        "diff": round(diff, 6),
        "se": round(se, 6),
        "ci_95_low": round(ci_low, 6),
        "ci_95_high": round(ci_high, 6),
        "lift_pct": round(lift_pct, 6) if lift_pct is not None else None,
        "lift_ci_95_low_pct": round(ci_lift_low, 4) if ci_lift_low is not None else None,
        "lift_ci_95_high_pct": round(ci_lift_high, 4) if ci_lift_high is not None else None,
        "t_stat": round(float(t_stat), 4),
        "df": round(df_w, 1),
        "p_value": float(p_val),
        "n_free": na,
        "n_control": nb,
    }


def two_prop_test(x_a: int, n_a: int, x_b: int, n_b: int) -> dict:
    """Two-proportion z-test (Wald CI for difference, pooled SE for p-value)."""
    pa = x_a / n_a
    pb = x_b / n_b
    diff = pa - pb
    se_wald = float(np.sqrt(pa * (1 - pa) / n_a + pb * (1 - pb) / n_b))
    p_pool = (x_a + x_b) / (n_a + n_b)
    se_pool = float(np.sqrt(p_pool * (1 - p_pool) * (1 / n_a + 1 / n_b)))
    z_stat = diff / se_pool if se_pool > 0 else 0.0
    p_val = float(2.0 * stats.norm.sf(abs(z_stat)))
    ci_low = diff - 1.959964 * se_wald
    ci_high = diff + 1.959964 * se_wald
    return {
        "free_delivery_rate": round(pa, 6),
        "control_rate": round(pb, 6),
        "diff": round(diff, 6),
        "diff_pp": round(diff * 100.0, 4),
        "ci_95_low": round(ci_low, 6),
        "ci_95_high": round(ci_high, 6),
        "ci_95_low_pp": round(ci_low * 100.0, 4),
        "ci_95_high_pp": round(ci_high * 100.0, 4),
        "lift_pct": round((pa / pb - 1.0) * 100.0, 4) if pb > 0 else None,
        "z_stat": round(float(z_stat), 4),
        "p_value": float(p_val),
        "conversions_free": int(x_a),
        "conversions_control": int(x_b),
        "n_free": int(n_a),
        "n_control": int(n_b),
    }


def main() -> None:
    data_dir = Path(r"F:\zippto-data")
    out_dir = Path("out")

    delivered = pd.read_csv(out_dir / "cleaned_orders.csv", parse_dates=["created_at_ist"])
    customers = pd.read_csv(data_dir / "customers.csv", parse_dates=["signup_date"])
    assignment = pd.read_csv(data_dir / "experiment_assignment.csv")

    users = assignment[["customer_id", "experiment_group", "assigned_at"]].merge(
        customers[["customer_id", "city", "signup_date"]],
        on="customer_id",
        how="left",
    )
    users["tenure_days"] = (LAUNCH_DATE - users["signup_date"]).dt.days

    # Pre-launch delivered orders (weeks 1-8)
    pre = delivered.loc[~delivered["since_launch"]]
    prior_agg = pre.groupby("customer_id", as_index=False).agg(prior_orders=("order_id", "count"))
    users = users.merge(prior_agg, on="customer_id", how="left")
    users["prior_orders"] = users["prior_orders"].fillna(0).astype(int)

    # Post-launch aggregates per assigned user
    sl = delivered.loc[delivered["since_launch"]].copy()
    sl_night = sl.loc[sl["is_night"]].copy()
    sl_day = sl.loc[~sl["is_night"]].copy()

    night_u = sl_night.groupby("customer_id", as_index=False).agg(
        night_orders=("order_id", "count"),
        night_gmv=("gmv", "sum"),
        night_delivery_fee=("delivery_fee", "sum"),
        night_margin_pre_sc=("margin_before_store_cost", "sum"),
    )
    day_u = sl_day.groupby("customer_id", as_index=False).agg(
        day_orders=("order_id", "count"),
        day_gmv=("gmv", "sum"),
        day_margin_pre_sc=("margin_before_store_cost", "sum"),
    )
    users = users.merge(night_u, on="customer_id", how="left").merge(day_u, on="customer_id", how="left")
    for col in ["night_orders", "night_gmv", "night_delivery_fee", "night_margin_pre_sc", "day_orders", "day_gmv", "day_margin_pre_sc"]:
        users[col] = users[col].fillna(0.0)
    users["night_converted"] = (users["night_orders"] >= 1).astype(int)
    users["total_margin_pre_sc"] = users["night_margin_pre_sc"] + users["day_margin_pre_sc"]

    u_free = users.loc[users["experiment_group"] == "free_delivery"]
    u_ctrl = users.loc[users["experiment_group"] == "control"]

    # --- 1. Randomisation checks ---
    n_free, n_ctrl = int(len(u_free)), int(len(u_ctrl))
    srm_chi2, srm_p = stats.chisquare([n_free, n_ctrl])

    city_ct = pd.crosstab(users["experiment_group"], users["city"])
    city_chi2, city_p, city_dof, _ = stats.chi2_contingency(city_ct)
    city_mix = {}
    for c in sorted(users["city"].unique()):
        city_mix[c] = {
            "free_delivery_pct": round(100.0 * float((u_free["city"] == c).mean()), 3),
            "control_pct": round(100.0 * float((u_ctrl["city"] == c).mean()), 3),
            "free_delivery_count": int((u_free["city"] == c).sum()),
            "control_count": int((u_ctrl["city"] == c).sum()),
        }

    prior_check = welch_test(u_free["prior_orders"].to_numpy(), u_ctrl["prior_orders"].to_numpy())
    tenure_check = welch_test(u_free["tenure_days"].to_numpy(), u_ctrl["tenure_days"].to_numpy())

    randomisation = {
        "group_sizes": {
            "free_delivery": n_free,
            "control": n_ctrl,
            "total": n_free + n_ctrl,
            "free_share_pct": round(100.0 * n_free / (n_free + n_ctrl), 3),
            "srm_chi2": round(float(srm_chi2), 4),
            "srm_p_value": float(srm_p),
            "balanced": bool(srm_p >= 0.01),
        },
        "city_mix": {
            "breakdown": city_mix,
            "chi2": round(float(city_chi2), 4),
            "dof": int(city_dof),
            "p_value": float(city_p),
            "balanced": bool(city_p >= 0.05),
        },
        "prior_orders_pre_launch": {**prior_check, "balanced": bool(prior_check["p_value"] >= 0.05)},
        "tenure_days_at_launch": {**tenure_check, "balanced": bool(tenure_check["p_value"] >= 0.05)},
    }

    # --- 2. Treatment effects ---
    n_ord_free = sl_night.loc[sl_night["experiment_group"] == "free_delivery"]
    n_ord_ctrl = sl_night.loc[sl_night["experiment_group"] == "control"]

    effects = {
        "night_conversion": two_prop_test(
            int(u_free["night_converted"].sum()), n_free,
            int(u_ctrl["night_converted"].sum()), n_ctrl,
        ),
        "night_orders_per_user": welch_test(u_free["night_orders"].to_numpy(), u_ctrl["night_orders"].to_numpy()),
        "night_aov_per_order": welch_test(n_ord_free["gmv"].to_numpy(), n_ord_ctrl["gmv"].to_numpy()),
        "night_margin_pre_store_cost_per_user": welch_test(
            u_free["night_margin_pre_sc"].to_numpy(), u_ctrl["night_margin_pre_sc"].to_numpy()
        ),
        "night_margin_pre_store_cost_per_order": welch_test(
            n_ord_free["margin_before_store_cost"].to_numpy(), n_ord_ctrl["margin_before_store_cost"].to_numpy()
        ),
        "night_delivery_fee_per_order": welch_test(
            n_ord_free["delivery_fee"].to_numpy(), n_ord_ctrl["delivery_fee"].to_numpy()
        ),
        "total_margin_pre_store_cost_per_user": welch_test(
            u_free["total_margin_pre_sc"].to_numpy(), u_ctrl["total_margin_pre_sc"].to_numpy()
        ),
        "day_orders_per_user": welch_test(u_free["day_orders"].to_numpy(), u_ctrl["day_orders"].to_numpy()),
    }

    # --- 3. Weekly novelty check (weeks 9 to 16) ---
    weekly_rows = []
    weeks = sorted(sl_night["week"].unique().tolist())
    free_ids = u_free[["customer_id"]]
    ctrl_ids = u_ctrl[["customer_id"]]

    for w in weeks:
        wn = sl_night.loc[sl_night["week"] == w]
        wf_counts = free_ids.merge(
            wn.loc[wn["experiment_group"] == "free_delivery"].groupby("customer_id").size().rename("n"),
            on="customer_id",
            how="left",
        )["n"].fillna(0.0).to_numpy()
        wc_counts = ctrl_ids.merge(
            wn.loc[wn["experiment_group"] == "control"].groupby("customer_id").size().rename("n"),
            on="customer_id",
            how="left",
        )["n"].fillna(0.0).to_numpy()
        wt = welch_test(wf_counts, wc_counts)
        launch_week = int(w - 8)
        w_margin_free = float(wn.loc[wn["experiment_group"] == "free_delivery", "margin_before_store_cost"].sum()) / n_free
        w_margin_ctrl = float(wn.loc[wn["experiment_group"] == "control", "margin_before_store_cost"].sum()) / n_ctrl
        weekly_rows.append(
            {
                "week": int(w),
                "launch_week": launch_week,
                "week_start": str(wn["order_date"].min()),
                "free_night_orders": int(wf_counts.sum()),
                "control_night_orders": int(wc_counts.sum()),
                "free_per_user": wt["free_delivery_mean"],
                "control_per_user": wt["control_mean"],
                "free_per_1000_users": round(wt["free_delivery_mean"] * 1000.0, 2),
                "control_per_1000_users": round(wt["control_mean"] * 1000.0, 2),
                "lift_pct": wt["lift_pct"],
                "lift_ci_95_low_pct": wt["lift_ci_95_low_pct"],
                "lift_ci_95_high_pct": wt["lift_ci_95_high_pct"],
                "p_value": wt["p_value"],
                "free_margin_pre_sc_per_user": round(w_margin_free, 4),
                "control_margin_pre_sc_per_user": round(w_margin_ctrl, 4),
                "margin_diff_per_user": round(w_margin_free - w_margin_ctrl, 4),
            }
        )

    lw_x = np.array([r["launch_week"] for r in weekly_rows], dtype=float)
    lift_y = np.array([r["lift_pct"] for r in weekly_rows], dtype=float)
    reg = stats.linregress(lw_x, lift_y)

    # First 2 weeks vs last 2 weeks
    early_lift_avg = float(np.mean([r["lift_pct"] for r in weekly_rows[:2]]))
    late_lift_avg = float(np.mean([r["lift_pct"] for r in weekly_rows[-2:]]))

    novelty = {
        "by_week": weekly_rows,
        "linear_trend": {
            "slope_pct_per_week": round(float(reg.slope), 4),
            "intercept_pct": round(float(reg.intercept), 4),
            "r_squared": round(float(reg.rvalue ** 2), 4),
            "p_value": float(reg.pvalue),
            "std_err": round(float(reg.stderr), 4),
        },
        "early_weeks_9_10_avg_lift_pct": round(early_lift_avg, 2),
        "late_weeks_15_16_avg_lift_pct": round(late_lift_avg, 2),
        "decay_pp": round(late_lift_avg - early_lift_avg, 2),
    }

    # --- 4. City-level experiment summary (for CFO decision) ---
    by_city = []
    for c in sorted(users["city"].unique()):
        uf_c = u_free.loc[u_free["city"] == c]
        uc_c = u_ctrl.loc[u_ctrl["city"] == c]
        ord_t = welch_test(uf_c["night_orders"].to_numpy(), uc_c["night_orders"].to_numpy())
        m_t = welch_test(uf_c["night_margin_pre_sc"].to_numpy(), uc_c["night_margin_pre_sc"].to_numpy())
        by_city.append(
            {
                "city": c,
                "free_per_user": ord_t["free_delivery_mean"],
                "control_per_user": ord_t["control_mean"],
                "lift_pct": ord_t["lift_pct"],
                "orders_p_value": ord_t["p_value"],
                "margin_pre_sc_diff_per_user": m_t["diff"],
                "margin_p_value": m_t["p_value"],
            }
        )

    output = {
        "randomisation": randomisation,
        "effects": effects,
        "novelty": novelty,
        "by_city": by_city,
    }

    with open(out_dir / "experiment.json", "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2)

    print("Saved out/experiment.json")
    print(
        f"  Randomisation: free={n_free:,}, control={n_ctrl:,}, SRM p={srm_p:.4f}, "
        f"city p={city_p:.4f}, prior orders p={prior_check['p_value']:.4f}, tenure p={tenure_check['p_value']:.4f}"
    )
    e = effects
    print(
        f"  Night orders/user: free={e['night_orders_per_user']['free_delivery_mean']:.4f}, "
        f"ctrl={e['night_orders_per_user']['control_mean']:.4f}, "
        f"lift=+{e['night_orders_per_user']['lift_pct']:.2f}% (p={e['night_orders_per_user']['p_value']:.2e})"
    )
    print(
        f"  Night margin pre-SC/user: free=Rs {e['night_margin_pre_store_cost_per_user']['free_delivery_mean']:.2f}, "
        f"ctrl=Rs {e['night_margin_pre_store_cost_per_user']['control_mean']:.2f}, "
        f"diff=Rs {e['night_margin_pre_store_cost_per_user']['diff']:.2f} "
        f"(p={e['night_margin_pre_store_cost_per_user']['p_value']:.2e})"
    )
    print(
        f"  Novelty trend: slope={reg.slope:.2f} pp/week, R2={reg.rvalue**2:.3f}, p={reg.pvalue:.4e} | "
        f"W9-10 avg +{early_lift_avg:.2f}% -> W15-16 avg +{late_lift_avg:.2f}%"
    )


if __name__ == "__main__":
    main()
