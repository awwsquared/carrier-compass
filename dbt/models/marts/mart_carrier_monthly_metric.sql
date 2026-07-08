-- Gold read-model: one row per carrier per month, with the honesty guard precomputed.
-- Mirrors the narrow carrier_monthly_metric design in docs/03-schema.md.
with base as (
    select
        usdot,
        date_trunc('month', insp_date)::date as month,
        count(*)                             as inspection_count,
        sum((vehicle_oos_total > 0)::int)    as veh_oos_events
    from {{ ref('stg_inspection') }}
    group by 1, 2
)
select
    (usdot::text || '-' || month::text)                as metric_id,   -- surrogate grain key
    usdot,
    month,
    inspection_count,
    round(100.0 * veh_oos_events / inspection_count, 1) as veh_oos_rate,
    (inspection_count >= 5)                            as data_sufficient  -- suppress small-n noise
from base
