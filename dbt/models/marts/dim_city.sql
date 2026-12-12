select
    city_slug,
    city_name,
    plate_code,
    region,
    latitude::double precision  as latitude,
    longitude::double precision as longitude
from {{ ref('cities') }}
