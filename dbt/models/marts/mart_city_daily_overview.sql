-- One row per city and day with weather, nearby seismic activity and the USD/TRY rate.
-- Combines all three sources; this is the main table behind the dashboard.
{% set radius_km = var('city_quake_radius_km') %}

with quakes_near_city as (
    select
        c.city_slug,
        e.occurred_date,
        count(*)         as earthquake_count,
        max(e.magnitude) as max_magnitude
    from {{ ref('fct_earthquakes') }} as e
    inner join {{ ref('dim_city') }} as c
        on {{ haversine_km('e.latitude', 'e.longitude', 'c.latitude', 'c.longitude') }} <= {{ radius_km }}
    group by c.city_slug, e.occurred_date
),

usd as (
    select rate_date, try_per_unit
    from {{ ref('fct_fx_daily') }}
    where currency_code = 'USD'
)

select
    w.city_slug,
    c.city_name,
    c.region,
    w.weather_date                          as date_day,
    w.temperature_min_c,
    w.temperature_max_c,
    w.precipitation_mm,
    w.wind_speed_max_kmh,
    coalesce(q.earthquake_count, 0)         as earthquakes_within_radius,
    q.max_magnitude                         as max_magnitude_within_radius,
    {{ radius_km }}                         as radius_km,
    fx.try_per_unit                         as usd_try,
    fx.rate_date                            as usd_try_rate_date
from {{ ref('fct_weather_daily') }} as w
inner join {{ ref('dim_city') }} as c using (city_slug)
left join quakes_near_city as q
    on q.city_slug = w.city_slug and q.occurred_date = w.weather_date
-- As-of join: latest ECB rate published on or before the day (covers weekends/holidays).
left join lateral (
    select u.rate_date, u.try_per_unit
    from usd as u
    where u.rate_date <= w.weather_date
    order by u.rate_date desc
    limit 1
) as fx on true
