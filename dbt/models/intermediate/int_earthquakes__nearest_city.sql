-- Attributes every earthquake to its nearest reference city (and that city's region).
select
    e.event_id,
    nearest.city_slug                    as nearest_city_slug,
    nearest.region                       as nearest_region,
    round(nearest.distance_km::numeric, 1) as distance_to_city_km
from {{ ref('stg_usgs__earthquakes') }} as e
cross join lateral (
    select
        c.city_slug,
        c.region,
        {{ haversine_km('e.latitude', 'e.longitude', 'c.latitude', 'c.longitude') }} as distance_km
    from {{ ref('cities') }} as c
    order by distance_km
    limit 1
) as nearest
