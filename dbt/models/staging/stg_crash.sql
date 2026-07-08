-- Staging view over silver crashes. A crash here does NOT imply carrier fault.
select
    report_number,
    report_seq_no,
    usdot,
    crash_date,
    report_state,
    coalesce(fatalities, 0) as fatalities,
    coalesce(injuries, 0)   as injuries,
    coalesce(tow_away, false) as tow_away,
    severity,                       -- fatal | injury | tow
    preventability                  -- not_preventable | not_reviewed
from {{ source('silver', 'crash') }}
