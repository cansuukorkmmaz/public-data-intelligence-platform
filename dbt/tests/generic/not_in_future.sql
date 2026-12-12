{# Fails for timestamps/dates later than now (plus an optional tolerance in hours). #}
{% test not_in_future(model, column_name, tolerance_hours=1) %}
select {{ column_name }} as value
from {{ model }}
where {{ column_name }} > now() + interval '{{ tolerance_hours }} hours'
{% endtest %}
