-- Calendar dimension covering all data plus a short look-ahead.
with bounds as (
    select least(
        date '2020-01-01',
        (select min(occurred_at)::date from {{ ref('stg_usgs__earthquakes') }}),
        (select min(rate_date) from {{ ref('stg_frankfurter__fx_rates') }}),
        (select min(weather_date) from {{ ref('stg_open_meteo__weather_daily') }})
    ) as first_day
)

select
    d::date                                 as date_day,
    extract(year from d)::int               as year,
    extract(quarter from d)::int            as quarter,
    extract(month from d)::int              as month,
    to_char(d, 'YYYY-MM')                   as year_month,
    extract(isodow from d)::int             as iso_day_of_week,
    extract(week from d)::int               as iso_week,
    extract(isodow from d) in (6, 7)        as is_weekend
from bounds,
    generate_series(bounds.first_day, current_date + 30, interval '1 day') as d
