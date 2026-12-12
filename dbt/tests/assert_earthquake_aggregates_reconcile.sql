-- Every earthquake in the fact table must be counted exactly once in the daily aggregate.
select 'mismatch' as issue
from (select count(*) as n from {{ ref('fct_earthquakes') }}) as f
cross join (select coalesce(sum(earthquake_count), 0) as n from {{ ref('agg_earthquakes_daily') }}) as a
where f.n <> a.n
