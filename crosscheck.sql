-- Independent DuckDB SQL cross-check directly from raw CSVs.
-- Placeholder {{DATA_DIR}} is replaced by crosscheck_duckdb.py (forward slashes).

WITH raw_orders AS (
    SELECT *
    FROM read_csv_auto('{{DATA_DIR}}/orders.csv', types={'order_id': 'VARCHAR', 'customer_id': 'VARCHAR', 'store_id': 'VARCHAR', 'rider_id': 'VARCHAR', 'city': 'VARCHAR', 'created_at': 'VARCHAR', 'source_system': 'VARCHAR', 'status': 'VARCHAR', 'promo_code': 'VARCHAR'})
),
stores AS (
    SELECT store_id, city, CAST(night_enabled AS BOOLEAN) AS night_enabled
    FROM read_csv_auto('{{DATA_DIR}}/stores.csv')
),
rider_costs AS (
    SELECT CAST(hour AS INTEGER) AS hour, CAST(rider_cost_per_order AS DOUBLE) AS rider_cost
    FROM read_csv_auto('{{DATA_DIR}}/cost_rider_by_hour.csv')
),
exp_assign AS (
    SELECT customer_id, experiment_group
    FROM read_csv_auto('{{DATA_DIR}}/experiment_assignment.csv')
),
std AS (
    SELECT
        order_id,
        customer_id,
        store_id,
        rider_id,
        CASE LOWER(TRIM(city))
            WHEN 'bombay' THEN 'Mumbai'
            WHEN 'mumbai' THEN 'Mumbai'
            WHEN 'bangalore' THEN 'Bengaluru'
            WHEN 'blr' THEN 'Bengaluru'
            WHEN 'bengaluru' THEN 'Bengaluru'
            WHEN 'gurgaon' THEN 'Gurugram'
            WHEN 'gurugram' THEN 'Gurugram'
            WHEN 'hyd' THEN 'Hyderabad'
            WHEN 'hyderabad' THEN 'Hyderabad'
        END AS city,
        CASE
            WHEN source_system = 'legacy_pos'
                THEN strptime(RTRIM(created_at, 'Z'), '%Y-%m-%dT%H:%M:%S') + INTERVAL 330 MINUTE
            ELSE strptime(created_at, '%Y-%m-%d %H:%M:%S')
        END AS created_at_ist,
        source_system,
        status,
        CAST(gmv AS DOUBLE) AS gmv,
        CAST(discount AS DOUBLE) AS discount,
        CAST(delivery_fee AS DOUBLE) AS delivery_fee,
        CAST(promised_minutes AS DOUBLE) AS promised_minutes,
        CAST(delivered_minutes AS DOUBLE) AS delivered_minutes,
        CAST(is_test AS BOOLEAN) AS is_test
    FROM raw_orders
),
dedup AS (
    SELECT *
    FROM (
        SELECT *, ROW_NUMBER() OVER (PARTITION BY order_id ORDER BY created_at_ist) AS rn
        FROM std
    )
    WHERE rn = 1
),
no_test AS (
    SELECT *
    FROM dedup
    WHERE NOT is_test AND customer_id <> 'C_TEST_QA'
),
refunds AS (
    SELECT
        LEFT(order_id, LENGTH(order_id) - 2) AS orig_order_id,
        SUM(-gmv) AS refund_amount
    FROM no_test
    WHERE status = 'REFUNDED'
    GROUP BY 1
),
delivered AS (
    SELECT
        o.order_id,
        o.customer_id,
        o.store_id,
        o.city,
        o.created_at_ist,
        CAST(o.created_at_ist AS DATE) AS order_date,
        EXTRACT(HOUR FROM o.created_at_ist)::INTEGER AS hour,
        (EXTRACT(HOUR FROM o.created_at_ist) < 4) AS is_night,
        (o.created_at_ist >= TIMESTAMP '2026-09-28 00:00:00') AS since_launch,
        o.gmv,
        COALESCE(r.refund_amount, 0.0) AS refund_amount,
        o.gmv - COALESCE(r.refund_amount, 0.0) AS net_gmv,
        o.discount,
        o.delivery_fee,
        0.22 * (o.gmv - o.discount) + o.delivery_fee AS net_revenue,
        rc.rider_cost,
        7.0 AS packaging_cost,
        (o.delivered_minutes <= o.promised_minutes) AS on_time,
        s.night_enabled,
        e.experiment_group
    FROM no_test o
    LEFT JOIN refunds r ON o.order_id = r.orig_order_id
    LEFT JOIN rider_costs rc ON EXTRACT(HOUR FROM o.created_at_ist)::INTEGER = rc.hour
    LEFT JOIN stores s ON o.store_id = s.store_id
    LEFT JOIN exp_assign e ON o.customer_id = e.customer_id
    WHERE o.status = 'DELIVERED'
),
sl_dates AS (
    SELECT DISTINCT order_date FROM delivered WHERE since_launch
),
store_nights AS (
    SELECT
        s.store_id,
        s.city,
        d.order_date,
        2300.0 AS night_store_cost
    FROM stores s
    CROSS JOIN sl_dates d
    WHERE s.night_enabled
),
headline AS (
    SELECT
        (SELECT COUNT(*) FROM raw_orders WHERE source_system = 'legacy_pos') AS raw_utc_rows,
        (SELECT COUNT(*) - COUNT(DISTINCT order_id) FROM raw_orders) AS duplicates_removed,
        (SELECT COUNT(*) FROM delivered) AS delivered_orders,
        (SELECT 100.0 * AVG(CASE WHEN is_night THEN 1.0 ELSE 0.0 END) FROM delivered WHERE since_launch) AS night_share_pct,
        (SELECT AVG(gmv) FROM delivered WHERE since_launch AND is_night) AS aov_night,
        (SELECT AVG(gmv) FROM delivered WHERE since_launch AND NOT is_night) AS aov_day,
        (SELECT 100.0 * AVG(CASE WHEN on_time THEN 1.0 ELSE 0.0 END) FROM delivered WHERE since_launch AND is_night) AS on_time_night_pct,
        (SELECT 100.0 * AVG(CASE WHEN on_time THEN 1.0 ELSE 0.0 END) FROM delivered WHERE since_launch AND NOT is_night) AS on_time_day_pct,
        (SELECT 100.0 * SUM(refund_amount) / SUM(gmv) FROM delivered WHERE since_launch AND is_night) AS refund_rate_night_pct,
        (SELECT 100.0 * SUM(refund_amount) / SUM(gmv) FROM delivered WHERE since_launch AND NOT is_night) AS refund_rate_day_pct,
        (SELECT (SUM(net_revenue - rider_cost - packaging_cost) - (SELECT SUM(night_store_cost) FROM store_nights)) / COUNT(*)
         FROM delivered WHERE since_launch AND is_night) AS margin_night,
        (SELECT SUM(net_revenue - rider_cost - packaging_cost) / COUNT(*)
         FROM delivered WHERE since_launch AND NOT is_night) AS margin_day,
        (SELECT 100.0 * AVG(CASE WHEN n >= 2 THEN 1.0 ELSE 0.0 END)
         FROM (SELECT customer_id, COUNT(*) AS n FROM delivered WHERE since_launch AND is_night GROUP BY 1)) AS night_repeat_rate_pct,
        (SELECT SUM(net_gmv) FROM delivered WHERE since_launch AND city = 'Bengaluru') AS net_gmv_bengaluru,
        (SELECT SUM(net_gmv) FROM delivered WHERE since_launch AND city = 'Mumbai') AS net_gmv_mumbai,
        (SELECT SUM(net_gmv) FROM delivered WHERE since_launch AND city = 'Gurugram') AS net_gmv_gurugram,
        (SELECT SUM(net_gmv) FROM delivered WHERE since_launch AND city = 'Hyderabad') AS net_gmv_hyderabad,
        (SELECT (SUM(net_revenue - rider_cost - packaging_cost) - (SELECT SUM(night_store_cost) FROM store_nights WHERE city = 'Hyderabad')) / COUNT(*)
         FROM delivered WHERE since_launch AND is_night AND city = 'Hyderabad') AS night_margin_hyderabad,
        (SELECT (SUM(net_revenue - rider_cost - packaging_cost) - (SELECT SUM(night_store_cost) FROM store_nights WHERE city = 'Gurugram')) / COUNT(*)
         FROM delivered WHERE since_launch AND is_night AND city = 'Gurugram') AS night_margin_gurugram,
        (SELECT (SUM(net_revenue - rider_cost - packaging_cost) - (SELECT SUM(night_store_cost) FROM store_nights WHERE city = 'Mumbai')) / COUNT(*)
         FROM delivered WHERE since_launch AND is_night AND city = 'Mumbai') AS night_margin_mumbai,
        (SELECT (SUM(net_revenue - rider_cost - packaging_cost) - (SELECT SUM(night_store_cost) FROM store_nights WHERE city = 'Bengaluru')) / COUNT(*)
         FROM delivered WHERE since_launch AND is_night AND city = 'Bengaluru') AS night_margin_bengaluru,
        (SELECT (SELECT COUNT(*) FROM delivered WHERE since_launch AND is_night AND experiment_group = 'free_delivery')::DOUBLE
                / (SELECT COUNT(*) FROM exp_assign WHERE experiment_group = 'free_delivery')) AS exp_free_per_user,
        (SELECT (SELECT COUNT(*) FROM delivered WHERE since_launch AND is_night AND experiment_group = 'control')::DOUBLE
                / (SELECT COUNT(*) FROM exp_assign WHERE experiment_group = 'control')) AS exp_control_per_user
)
SELECT
    *,
    100.0 * (exp_free_per_user / exp_control_per_user - 1.0) AS exp_lift_pct
FROM headline;
