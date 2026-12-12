{{
    config(
        materialized='incremental',
        unique_key='event_id',
        incremental_strategy='delete+insert',
        on_schema_change='fail',
        indexes=[
            {'columns': ['event_id'], 'unique': true},
            {'columns': ['occurred_date']},
        ],
    )
}}

-- One row per earthquake (other event types such as quarry blasts are excluded).
-- Incremental: only events revised since the last build are reprocessed.
with events as (
    select *
    from {{ ref('stg_usgs__earthquakes') }}
    where event_type = 'earthquake'
    {% if is_incremental() %}
      and source_updated_at > (select coalesce(max(source_updated_at), '-infinity') from {{ this }})
    {% endif %}
)

select
    e.event_id,
    e.occurred_at,
    (e.occurred_at at time zone 'Europe/Istanbul')::date as occurred_date,
    e.magnitude,
    e.magnitude_type,
    case
        when e.magnitude is null then 'unknown'
        when e.magnitude < 4 then 'minor'
        when e.magnitude < 5 then 'light'
        when e.magnitude < 6 then 'moderate'
        when e.magnitude < 7 then 'strong'
        when e.magnitude < 8 then 'major'
        else 'great'
    end as magnitude_class,
    e.depth_km,
    case
        when e.depth_km < 70 then 'shallow'
        when e.depth_km < 300 then 'intermediate'
        else 'deep'
    end as depth_class,
    e.latitude,
    e.longitude,
    e.place,
    n.nearest_city_slug,
    n.nearest_region,
    n.distance_to_city_km,
    e.review_status,
    e.pager_alert,
    e.has_tsunami_flag,
    e.felt_reports,
    e.significance,
    e.event_url,
    e.source_updated_at
from events as e
inner join {{ ref('int_earthquakes__nearest_city') }} as n using (event_id)
