-- Gold read-model: ONE row per current carrier — the profile page's hot path.
-- Joins current SCD-2 carrier attributes to rolled-up inspection + violation activity.
with insp as (
    select
        usdot,
        count(*)                                   as insp_count,
        max(insp_date)                             as last_insp_date,
        sum(viol_total)                            as viol_total,
        round(100.0 * sum((vehicle_oos_total > 0)::int) / nullif(count(*), 0), 1) as veh_oos_rate,
        round(100.0 * sum((driver_oos_total  > 0)::int) / nullif(count(*), 0), 1) as drv_oos_rate
    from {{ ref('stg_inspection') }}
    group by usdot
),
viol as (
    select usdot, count(*) as viol_rows, sum(is_oos::int) as viol_oos
    from {{ ref('stg_violation') }}
    group by usdot
),
crash as (
    select
        usdot,
        count(*)                              as crash_count,
        sum((severity = 'fatal')::int)        as fatal_crashes,
        sum((severity = 'injury')::int)       as injury_crashes,
        sum((severity = 'tow')::int)          as tow_crashes,
        sum((preventability = 'not_reviewed')::int) as crashes_not_reviewed
    from {{ ref('stg_crash') }}
    group by usdot
)
select
    c.usdot,
    c.legal_name,
    c.dba_name,
    c.status,
    c.phy_state,
    c.mc_docket,
    c.authority_status,                                  -- active | inactive | none (from census dockets)
    c.safety_rating,                                     -- null = not rated (the default, by design)
    c.power_units,
    c.total_drivers,
    c.mcs150_date                       as census_as_of, -- freshness of self-reported fields
    coalesce(i.insp_count, 0)           as insp_count,
    i.last_insp_date                    as events_through,
    coalesce(i.viol_total, 0)           as viol_total,
    i.veh_oos_rate,
    i.drv_oos_rate,
    coalesce(v.viol_oos, 0)             as violation_oos_count,
    coalesce(cr.crash_count, 0)         as crash_count,
    coalesce(cr.fatal_crashes, 0)       as fatal_crashes,
    coalesce(cr.injury_crashes, 0)      as injury_crashes,
    coalesce(cr.tow_crashes, 0)         as tow_crashes,
    coalesce(cr.crashes_not_reviewed, 0) as crashes_not_reviewed,  -- "fault not implied" context
    -- EXPOSURE NORMALIZATION: crashes per 100 power units — makes big and small fleets comparable.
    -- Denominator is self-reported (MCS-150), so this is directional, not exact.
    case when c.power_units is not null and c.power_units > 0
         then round(coalesce(cr.crash_count, 0)::numeric / c.power_units * 100, 2)
    end                                 as crashes_per_100_pu,
    (c.power_units is not null and c.power_units >= 25) as exposure_sufficient,  -- suppress tiny-fleet noise
    (coalesce(i.insp_count, 0) >= 5)    as data_sufficient   -- honesty guard for any derived trend
from {{ ref('stg_carrier') }} c
left join insp i  on i.usdot  = c.usdot
left join viol v  on v.usdot  = c.usdot
left join crash cr on cr.usdot = c.usdot
