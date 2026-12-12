{#
  Use the configured custom schema as-is (staging, intermediate, marts, seeds) instead of
  dbt's default "<target_schema>_<custom_schema>" naming, so consumers see stable names.
#}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- if custom_schema_name is none -%}
        {{ target.schema }}
    {%- else -%}
        {{ custom_schema_name | trim }}
    {%- endif -%}
{%- endmacro %}
