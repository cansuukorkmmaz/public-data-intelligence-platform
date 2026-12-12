with source as (
    select * from {{ source('raw', 'fx_rates') }}
)

select
    record_key                          as fx_rate_id,
    (payload ->> 'date')::date          as rate_date,
    payload ->> 'base'                  as base_currency,
    payload ->> 'quote'                 as quote_currency,
    (payload ->> 'rate')::numeric(20, 8) as rate,
    last_changed_at                     as loaded_at
from source
