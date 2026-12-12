-- Daily TRY price per currency with change and moving averages.
-- Windows count ECB business days (rows), not calendar days.
select
    rate_date,
    currency_code,
    try_per_unit,
    round(
        100 * (try_per_unit / lag(try_per_unit) over w - 1), 4
    ) as change_pct_1d,
    round(avg(try_per_unit) over (w rows between 6 preceding and current row), 6)  as moving_avg_7d,
    round(avg(try_per_unit) over (w rows between 29 preceding and current row), 6) as moving_avg_30d
from {{ ref('int_fx__try_cross_rates') }}
window w as (partition by currency_code order by rate_date)
