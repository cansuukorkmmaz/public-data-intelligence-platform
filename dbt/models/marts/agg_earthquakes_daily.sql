-- Daily earthquake activity per region (region of the nearest reference city).
select
    occurred_date,
    nearest_region                              as region,
    count(*)                                    as earthquake_count,
    count(*) filter (where magnitude >= 4)      as m4_plus_count,
    max(magnitude)                              as max_magnitude,
    round(avg(depth_km), 1)                     as avg_depth_km
from {{ ref('fct_earthquakes') }}
group by occurred_date, nearest_region
