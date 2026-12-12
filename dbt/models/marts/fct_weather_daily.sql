select
    w.city_slug,
    w.weather_date,
    w.temperature_min_c,
    w.temperature_mean_c,
    w.temperature_max_c,
    w.temperature_max_c - w.temperature_min_c as temperature_range_c,
    w.precipitation_mm,
    coalesce(w.precipitation_mm >= 1, false)  as is_wet_day,
    w.wind_speed_max_kmh,
    w.wmo_weather_code
from {{ ref('stg_open_meteo__weather_daily') }} as w
