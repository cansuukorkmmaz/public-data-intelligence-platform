-- Turkish lira price of one unit of each currency, derived from EUR-based ECB rates:
--   TRY per X = (TRY per EUR) / (X per EUR)
with eur_rates as (
    select rate_date, quote_currency, rate
    from {{ ref('stg_frankfurter__fx_rates') }}
    where base_currency = 'EUR'
),

eur_try as (
    select rate_date, rate as try_per_eur
    from eur_rates
    where quote_currency = 'TRY'
),

currencies as (
    select rate_date, quote_currency as currency_code, rate as units_per_eur
    from eur_rates
    where quote_currency <> 'TRY'
    union all
    select rate_date, 'EUR', 1.0
    from eur_try
)

select
    c.rate_date,
    c.currency_code,
    round(t.try_per_eur / c.units_per_eur, 6) as try_per_unit
from currencies as c
inner join eur_try as t using (rate_date)
