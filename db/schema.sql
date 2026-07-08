-- Carrier Compass — PostgreSQL 16 / PostGIS schema (silver core).
-- Real declarative partitioning + PostGIS, derived from docs/03-schema.md and validated by the PoCs.
-- Applied by pipeline/pg_stack_poc.py against the dockerized PostGIS dev DB.

create extension if not exists postgis;
create extension if not exists pg_trgm;

-- ---------------------------------------------------------------------------
-- provenance: every fact-bearing row points back to the file it came from
-- ---------------------------------------------------------------------------
create table if not exists source_snapshot (
    snapshot_id    bigint generated always as identity primary key,
    source_system  text not null,
    snapshot_date  date not null,
    schema_version text not null,
    source_uri     text,
    file_checksum  text not null,
    row_count      integer,
    status         text not null default 'ingesting',
    ingested_at    timestamptz not null default now(),
    unique (source_system, file_checksum)
);

-- ---------------------------------------------------------------------------
-- carrier: durable entity spine + SCD-2 attribute history
-- ---------------------------------------------------------------------------
create table if not exists carrier_entity (
    usdot                    integer primary key,
    first_seen               date,
    last_seen                date,
    possible_successor_usdot integer references carrier_entity(usdot)
);

create table if not exists carrier (
    carrier_sk        bigint generated always as identity primary key,
    usdot             integer not null references carrier_entity(usdot),
    legal_name        text,
    dba_name          text,
    status            text,
    phy_city          text,
    phy_state         char(2),
    phy_zip           text,
    phy_geom          geography(Point, 4326),        -- HQ location (geocoded later)
    power_units       integer,                        -- self-reported (MCS-150), low trust
    total_drivers     integer,                        -- self-reported, low trust
    fleetsize         integer,
    mc_docket         text,
    authority_status  text,                           -- from census docket status (active|inactive|none)
    hm_flag           text,
    prior_revoke_flag text,
    prior_revoke_dot  integer,                        -- reincarnation signal (real field)
    safety_rating     text,
    safety_rating_date date,
    mcs150_date       date,                           -- freshness of self-reported fields
    valid_from        date not null default current_date,
    valid_to          date,
    is_current        boolean not null default true,
    row_hash          bytea,
    source_snapshot_id bigint references source_snapshot(snapshot_id)
);
create index if not exists carrier_current_idx on carrier(usdot) where is_current;
create index if not exists carrier_name_trgm on carrier using gin (legal_name gin_trgm_ops);

-- ---------------------------------------------------------------------------
-- inspection: EVENT table, declaratively partitioned by inspection date
-- (partition key must be in the PK for declarative partitioning)
-- ---------------------------------------------------------------------------
create table if not exists inspection (
    inspection_id     bigint  not null,
    usdot             integer not null,
    insp_date         date    not null,
    report_state      char(2),
    insp_level        smallint,
    viol_total        smallint,
    oos_total         smallint,
    driver_oos_total  smallint,
    vehicle_oos_total smallint,
    insp_geom         geography(Point, 4326),
    change_ts         text,                           -- 'YYYYMMDDHHMM' correction-wins guard
    source_snapshot_id bigint references source_snapshot(snapshot_id),
    primary key (inspection_id, insp_date)
) partition by range (insp_date);
create index if not exists inspection_usdot_idx on inspection (usdot, insp_date);
create index if not exists inspection_geom_idx  on inspection using gist (insp_geom);

-- ---------------------------------------------------------------------------
-- violation: EVENT table, partitioned by violation date.
-- Source file has NO dot_number/insp_date -> usdot + viol_date are enriched
-- from the parent inspection during load (proven finding, docs/05).
-- ---------------------------------------------------------------------------
create table if not exists violation (
    insp_violation_id bigint not null,
    inspection_id     bigint not null,
    usdot             integer,
    viol_date         date not null,
    viol_code         text,
    code_system       text,                           -- taxonomy era (legacy_950 | fmcsa_current)
    category_id       integer,
    is_oos            boolean,
    change_ts         text,
    source_snapshot_id bigint references source_snapshot(snapshot_id),
    primary key (insp_violation_id, viol_date)
) partition by range (viol_date);
create index if not exists violation_insp_idx on violation (inspection_id);

-- ---------------------------------------------------------------------------
-- crash: EVENT table, partitioned by crash date.
-- Source (SMS Input - Crash) HAS dot_number (unlike violations) but NO change_date,
-- so upserts key on (report_number, report_seq_no) without a correction-wins guard.
-- 'preventability' reflects FMCSA's Crash Preventability Determination Program:
-- most crashes are 'not_reviewed'; a crash appearing here does NOT imply carrier fault.
-- ---------------------------------------------------------------------------
create table if not exists crash (
    report_number   text     not null,
    report_seq_no   smallint not null,
    usdot           integer,
    crash_date      date     not null,
    report_state    char(2),
    fatalities      smallint,
    injuries        smallint,
    tow_away        boolean,
    severity        text,                           -- derived: fatal | injury | tow
    preventability  text,                           -- not_preventable | not_reviewed
    hazmat_released boolean,
    crash_geom      geography(Point, 4326),
    source_snapshot_id bigint references source_snapshot(snapshot_id),
    primary key (report_number, report_seq_no, crash_date)
) partition by range (crash_date);
create index if not exists crash_usdot_idx on crash (usdot, crash_date);

-- Note: event.usdot FK to carrier_entity is intentionally omitted in the PoC because the
-- census sample and event sample cover different carriers. Production enforces it once the
-- full census population is loaded.
