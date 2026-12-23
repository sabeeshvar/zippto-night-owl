"""Zippto Night Owl — Interactive Post-Launch Analytics Dashboard."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st


BASE_DIR = Path(__file__).resolve().parent
HOUR_BAND_ORDER = ["Night 00-04", "Early 04-10", "Midday 10-18", "Evening 18-24"]
CITY_ORDER = ["Bengaluru", "Mumbai", "Gurugram", "Hyderabad"]


st.set_page_config(
    page_title="Zippto Night Owl Analytics",
    page_icon="🦉",
    layout="wide",
)


@st.cache_data
def load_data() -> tuple[pd.DataFrame, pd.DataFrame]:
    df = pd.read_csv(BASE_DIR / "dashboard_data.csv.gz")
    users = pd.read_csv(BASE_DIR / "experiment_users.csv")
    df["hour_band"] = pd.Categorical(df["hour_band"], categories=HOUR_BAND_ORDER, ordered=True)
    df["on_time"] = df["on_time"].astype(bool)
    return df, users


df, users = load_data()

# --- Header ---
st.title("Zippto Night Owl — Post-Launch Analytics")
st.caption(
    "Cleaned delivered orders since night-delivery launch (28 Sep 2026, Weeks 9–16, IST). "
    "Night = 00:00–03:59 IST. Contribution margin includes Rs 2,300/store-night fixed cost."
)

# --- Sidebar Filters ---
st.sidebar.header("Filters")

all_cities = sorted(df["city"].unique().tolist(), key=lambda c: CITY_ORDER.index(c) if c in CITY_ORDER else 99)
sel_cities = st.sidebar.multiselect("City", options=all_cities, default=all_cities)

sel_bands = st.sidebar.multiselect("Hour Band", options=HOUR_BAND_ORDER, default=HOUR_BAND_ORDER)

all_weeks = sorted(df["week"].unique().tolist())
sel_weeks = st.sidebar.multiselect("Week (since launch = W9–W16)", options=all_weeks, default=all_weeks)

all_groups = sorted(df["experiment_group"].unique().tolist())
sel_groups = st.sidebar.multiselect("Experiment Group", options=all_groups, default=all_groups)

st.sidebar.divider()
st.sidebar.markdown(
    "**CFO Recommendation**\n\n"
    "- End `free_delivery` promo\n"
    "- Pause night delivery in **Hyderabad** & **Gurugram**\n"
    "- Keep **Bengaluru** & **Mumbai**, re-test with fewer night stores"
)

if not (sel_cities and sel_bands and sel_weeks and sel_groups):
    st.warning("Select at least one value in each filter to display metrics and charts.")
    st.stop()

fdf = df[
    df["city"].isin(sel_cities)
    & df["hour_band"].isin(sel_bands)
    & df["week"].isin(sel_weeks)
    & df["experiment_group"].isin(sel_groups)
].copy()

if fdf.empty:
    st.warning("No orders match the current filter selection.")
    st.stop()

# --- KPI Row ---
total_orders = len(fdf)
net_gmv = float(fdf["net_gmv"].sum())
aov = float(fdf["gmv"].mean())
margin_per_order = float(fdf["margin"].sum() / total_orders)
on_time_pct = float(fdf["on_time"].mean() * 100.0)

night_fdf = fdf[fdf["band"] == "Night"]
if len(night_fdf) > 0:
    night_cust = night_fdf.groupby("customer_id").size()
    repeat_rate = float((night_cust >= 2).mean() * 100.0)
    repeat_label = f"{repeat_rate:.2f}%"
else:
    repeat_label = "N/A"

k1, k2, k3, k4, k5, k6 = st.columns(6)
k1.metric("Orders", f"{total_orders:,}")
k2.metric("Net GMV", f"₹{net_gmv / 1e6:,.2f}M")
k3.metric("AOV", f"₹{aov:,.2f}")
k4.metric("Margin / Order", f"₹{margin_per_order:,.2f}")
k5.metric("Night Repeat Rate", repeat_label)
k6.metric("On-Time %", f"{on_time_pct:.2f}%")

st.divider()

# --- Charts Row 1 ---
c1, c2 = st.columns(2)

with c1:
    st.subheader("Contribution Margin per Order by Hour Band")
    hb_agg = (
        fdf.groupby("hour_band", observed=True, as_index=False)
        .agg(orders=("order_id", "count"), total_margin=("margin", "sum"))
    )
    hb_agg["margin_per_order"] = hb_agg["total_margin"] / hb_agg["orders"]
    hb_agg["color"] = hb_agg["margin_per_order"].apply(lambda v: "#d62728" if v < 0 else "#2ca02c")
    fig_hb = go.Figure(
        go.Bar(
            x=hb_agg["hour_band"].astype(str),
            y=hb_agg["margin_per_order"],
            marker_color=hb_agg["color"],
            text=hb_agg["margin_per_order"].apply(lambda v: f"₹{v:.2f}"),
            textposition="outside",
            hovertemplate="<b>%{x}</b><br>Margin/Order: ₹%{y:.2f}<br>Orders: %{customdata:,}<extra></extra>",
            customdata=hb_agg["orders"],
        )
    )
    fig_hb.add_hline(y=0, line_dash="dash", line_color="#666")
    fig_hb.update_layout(
        yaxis_title="₹ per Order",
        xaxis_title="",
        height=370,
        margin=dict(t=25, b=40, l=50, r=20),
    )
    st.plotly_chart(fig_hb, width="stretch")

with c2:
    st.subheader("Weekly Delivered Orders (Night vs Day)")
    wk_agg = (
        fdf.groupby(["week", "band"], as_index=False)
        .agg(orders=("order_id", "count"))
        .sort_values("week")
    )
    fig_wk = px.bar(
        wk_agg,
        x="week",
        y="orders",
        color="band",
        barmode="stack",
        color_discrete_map={"Night": "#1f4e79", "Day": "#7fa6c9"},
        labels={"week": "Week (W9 = Launch Week 1)", "orders": "Delivered Orders", "band": "Band"},
    )
    fig_wk.update_layout(
        xaxis=dict(dtick=1),
        height=370,
        margin=dict(t=25, b=40, l=50, r=20),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )
    st.plotly_chart(fig_wk, width="stretch")

# --- Charts Row 2 ---
c3, c4 = st.columns(2)

with c3:
    st.subheader("Contribution Margin per Order by City & Band")
    cb_agg = (
        fdf.groupby(["city", "band"], as_index=False)
        .agg(orders=("order_id", "count"), total_margin=("margin", "sum"))
    )
    cb_agg["margin_per_order"] = cb_agg["total_margin"] / cb_agg["orders"]
    fig_cb = px.bar(
        cb_agg,
        x="city",
        y="margin_per_order",
        color="band",
        barmode="group",
        category_orders={"city": CITY_ORDER, "band": ["Night", "Day"]},
        color_discrete_map={"Night": "#d62728", "Day": "#2ca02c"},
        text_auto=".2f",
        labels={"city": "City", "margin_per_order": "₹ per Order", "band": "Band"},
    )
    fig_cb.add_hline(y=0, line_dash="dash", line_color="#666")
    fig_cb.update_traces(textposition="outside")
    fig_cb.update_layout(
        height=390,
        margin=dict(t=25, b=40, l=50, r=20),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )
    st.plotly_chart(fig_cb, width="stretch")

with c4:
    st.subheader("Novelty Check: Weekly Night Orders per 1,000 Users")
    nov_base = df[
        df["city"].isin(sel_cities)
        & df["week"].isin(sel_weeks)
        & df["experiment_group"].isin(sel_groups)
        & (df["band"] == "Night")
    ]
    user_denoms = (
        users[users["experiment_group"].isin(sel_groups)]
        .groupby("experiment_group")["customer_id"]
        .nunique()
        .to_dict()
    )
    if nov_base.empty or not user_denoms:
        st.info("No night orders in the selected filters for the novelty check chart.")
    else:
        nov_agg = (
            nov_base.groupby(["week", "experiment_group"], as_index=False)
            .agg(night_orders=("order_id", "count"))
        )
        nov_agg["users"] = nov_agg["experiment_group"].map(user_denoms)
        nov_agg["orders_per_1000"] = nov_agg["night_orders"] / nov_agg["users"] * 1000.0
        fig_nov = px.line(
            nov_agg.sort_values("week"),
            x="week",
            y="orders_per_1000",
            color="experiment_group",
            markers=True,
            color_discrete_map={"free_delivery": "#e67e22", "control": "#2980b9"},
            labels={
                "week": "Week (W9 = Launch Week 1)",
                "orders_per_1000": "Night Orders / 1,000 Assigned Users",
                "experiment_group": "Group",
            },
        )
        fig_nov.update_layout(
            xaxis=dict(dtick=1),
            height=390,
            margin=dict(t=25, b=40, l=50, r=20),
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        )
        st.plotly_chart(fig_nov, width="stretch")
        if len(sel_cities) < len(all_cities):
            st.caption(
                "Note: Numerator respects City filter; denominator uses all assigned users per group "
                "in `experiment_users.csv` (user-level city is not included in the compact file)."
            )

st.divider()

# --- Drill-Down Table ---
st.subheader("Drill-Down Unit Economics Table")
group_label_map = {
    "City": "city",
    "Store": "store",
    "Hour Band": "hour_band",
    "Week": "week",
    "Experiment Group": "experiment_group",
}
dim_label = st.selectbox("Group by", options=list(group_label_map.keys()), index=0)
dim_col = group_label_map[dim_label]

tbl = (
    fdf.groupby(dim_col, observed=True, as_index=False)
    .agg(
        orders=("order_id", "count"),
        gmv=("gmv", "sum"),
        refund=("refund", "sum"),
        net_gmv=("net_gmv", "sum"),
        net_revenue=("net_revenue", "sum"),
        rider_cost=("rider_cost", "sum"),
        packaging_cost=("packaging_cost", "sum"),
        store_cost=("store_cost", "sum"),
        total_margin=("margin", "sum"),
        on_time_rate=("on_time", "mean"),
    )
)
tbl["aov"] = tbl["gmv"] / tbl["orders"]
tbl["refund_rate_pct"] = tbl["refund"] / tbl["gmv"] * 100.0
tbl["on_time_pct"] = tbl["on_time_rate"] * 100.0
tbl["net_rev_per_order"] = tbl["net_revenue"] / tbl["orders"]
tbl["rider_per_order"] = tbl["rider_cost"] / tbl["orders"]
tbl["pkg_per_order"] = tbl["packaging_cost"] / tbl["orders"]
tbl["store_per_order"] = tbl["store_cost"] / tbl["orders"]
tbl["margin_per_order"] = tbl["total_margin"] / tbl["orders"]

display_cols = [
    dim_col,
    "orders",
    "net_gmv",
    "aov",
    "refund_rate_pct",
    "on_time_pct",
    "net_rev_per_order",
    "rider_per_order",
    "pkg_per_order",
    "store_per_order",
    "margin_per_order",
    "total_margin",
]
display_tbl = tbl[display_cols].rename(
    columns={
        dim_col: dim_label,
        "orders": "Orders",
        "net_gmv": "Net GMV (₹)",
        "aov": "AOV (₹)",
        "refund_rate_pct": "Refund %",
        "on_time_pct": "On-Time %",
        "net_rev_per_order": "Net Rev/Ord (₹)",
        "rider_per_order": "Rider/Ord (₹)",
        "pkg_per_order": "Pkg/Ord (₹)",
        "store_per_order": "Store/Ord (₹)",
        "margin_per_order": "Margin/Ord (₹)",
        "total_margin": "Total Margin (₹)",
    }
)
display_tbl = display_tbl.sort_values("Total Margin (₹)", ascending=False)

st.dataframe(
    display_tbl,
    width="stretch",
    hide_index=True,
    column_config={
        "Orders": st.column_config.NumberColumn(format="%d"),
        "Net GMV (₹)": st.column_config.NumberColumn(format="₹%.2f"),
        "AOV (₹)": st.column_config.NumberColumn(format="₹%.2f"),
        "Refund %": st.column_config.NumberColumn(format="%.2f%%"),
        "On-Time %": st.column_config.NumberColumn(format="%.2f%%"),
        "Net Rev/Ord (₹)": st.column_config.NumberColumn(format="₹%.2f"),
        "Rider/Ord (₹)": st.column_config.NumberColumn(format="₹%.2f"),
        "Pkg/Ord (₹)": st.column_config.NumberColumn(format="₹%.2f"),
        "Store/Ord (₹)": st.column_config.NumberColumn(format="₹%.2f"),
        "Margin/Ord (₹)": st.column_config.NumberColumn(format="₹%.2f"),
        "Total Margin (₹)": st.column_config.NumberColumn(format="₹%.2f"),
    },
)
