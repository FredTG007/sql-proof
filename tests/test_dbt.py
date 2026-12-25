import pytest

from sql_pdd.dbt import TemplateError, resolve_jinja


def test_ref_single_and_double_quotes():
    assert resolve_jinja("select * from {{ ref('orders') }} join {{ref(\"customers\")}} using (id)") == \
        "select * from orders join customers using (id)"


def test_ref_with_package_uses_model_name():
    assert resolve_jinja("select * from {{ ref('jaffle', 'orders') }}") == "select * from orders"


def test_source_resolves_to_table_name_and_prefixed_style():
    sql = "select * from {{ source('stripe', 'payments') }}"
    assert resolve_jinja(sql) == "select * from payments"
    assert resolve_jinja(sql, source_style="prefixed") == "select * from stripe_payments"


def test_config_and_comments_removed_trailing_semicolon_stripped():
    sql = "{{ config(materialized='table', tags=['a']) }}\n{# note #}select 1 as x;"
    assert resolve_jinja(sql) == "select 1 as x"


def test_unsupported_jinja_raises():
    with pytest.raises(TemplateError):
        resolve_jinja("select * from t where d > {{ var('start') }}")
    with pytest.raises(TemplateError):
        resolve_jinja("{% if true %}select 1{% endif %}")
