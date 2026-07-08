-- Current-version carrier attributes (SCD-2: only the live row per carrier).
select
    usdot,
    legal_name,
    dba_name,
    status,
    phy_city,
    phy_state,
    power_units,        -- self-reported (MCS-150), low trust
    total_drivers,      -- self-reported, low trust
    mc_docket,
    authority_status,   -- operating authority from census docket status
    safety_rating,
    mcs150_date,        -- freshness of the self-reported fields
    valid_from
from {{ source('silver', 'carrier') }}
where is_current
