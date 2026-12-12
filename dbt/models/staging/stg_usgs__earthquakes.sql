with source as (
    select * from {{ source('raw', 'earthquakes') }}
)

select
    record_key                                                          as event_id,
    to_timestamp((payload -> 'properties' ->> 'time')::bigint / 1000.0)    as occurred_at,
    to_timestamp((payload -> 'properties' ->> 'updated')::bigint / 1000.0) as source_updated_at,
    (payload -> 'properties' ->> 'mag')::numeric(4, 2)                  as magnitude,
    lower(payload -> 'properties' ->> 'magType')                        as magnitude_type,
    payload -> 'properties' ->> 'place'                                 as place,
    (payload -> 'geometry' -> 'coordinates' ->> 1)::double precision    as latitude,
    (payload -> 'geometry' -> 'coordinates' ->> 0)::double precision    as longitude,
    (payload -> 'geometry' -> 'coordinates' ->> 2)::numeric(7, 2)       as depth_km,
    payload -> 'properties' ->> 'type'                                  as event_type,
    payload -> 'properties' ->> 'status'                                as review_status,
    coalesce((payload -> 'properties' ->> 'tsunami')::int = 1, false)   as has_tsunami_flag,
    (payload -> 'properties' ->> 'felt')::int                           as felt_reports,
    payload -> 'properties' ->> 'alert'                                 as pager_alert,
    (payload -> 'properties' ->> 'sig')::int                            as significance,
    payload -> 'properties' ->> 'url'                                   as event_url,
    last_changed_at                                                     as loaded_at
from source
