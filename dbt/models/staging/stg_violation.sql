-- Staging view over silver violations (usdot + viol_date already enriched from parent inspection).
select
    insp_violation_id,
    inspection_id,
    usdot,
    viol_date,
    viol_code,
    code_system,
    category_id,
    coalesce(is_oos, false) as is_oos
from {{ source('silver', 'violation') }}
