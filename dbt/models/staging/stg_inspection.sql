-- Staging view over the silver inspection table (clean pass-through of the columns the marts use).
select
    inspection_id,
    usdot,
    insp_date,
    report_state,
    insp_level,
    coalesce(viol_total, 0)        as viol_total,
    coalesce(oos_total, 0)         as oos_total,
    coalesce(vehicle_oos_total, 0) as vehicle_oos_total,
    coalesce(driver_oos_total, 0)  as driver_oos_total
from {{ source('silver', 'inspection') }}
