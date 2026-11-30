from scripts.apply_lf_governance import pii_columns


def test_customer_identifiers_are_declared_pii():
    pii = pii_columns()
    expected = {"first_name", "last_name", "email"}
    assert pii[("sde_bronze", "customers")] == expected
    assert pii[("sde_silver", "slv_customer_versions")] == expected


def test_only_customer_tables_hold_pii():
    assert {table for _, table in pii_columns()} == {"customers", "slv_customer_versions"}
