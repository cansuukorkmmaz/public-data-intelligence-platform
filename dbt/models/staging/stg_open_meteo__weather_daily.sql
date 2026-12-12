with source as (
    select * from {{ source('raw', 'weather_daily') }}
)

select
    record_key                                          as weather_day_id,
    payload ->> 'city'                                  as city_slug,
    (payload ->> 'date')::date                          as weather_date,
    (payload ->> 'weather_code')::smallint              as wmo_weather_code,
    (payload ->> 'temperature_2m_max')::numeric(5, 2)   as temperature_max_c,
    (payload ->> 'temperature_2m_min')::numeric(5, 2)   as temperature_min_c,
    (payload ->> 'temperature_2m_mean')::numeric(5, 2)  as temperature_mean_c,
    (payload ->> 'precipitation_sum')::numeric(6, 2)    as precipitation_mm,
    (payload ->> 'wind_speed_10m_max')::numeric(6, 2)   as wind_speed_max_kmh,
    last_changed_at                                     as loaded_at
from source
