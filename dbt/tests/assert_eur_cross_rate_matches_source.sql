-- The derived TRY price of 1 EUR must equal the published EUR->TRY rate.
select x.rate_date, x.try_per_unit, s.rate
from {{ ref('int_fx__try_cross_rates') }} as x
inner join {{ ref('stg_frankfurter__fx_rates') }} as s
    on s.rate_date = x.rate_date
   and s.base_currency = 'EUR'
   and s.quote_currency = 'TRY'
where x.currency_code = 'EUR'
  and abs(x.try_per_unit - s.rate) > 0.000001
