from scripts.apply_lf_governance import classified_columns, column_tag_changes, pii_columns

PAYROLL = {"gross_salaries", "employer_contributions", "withholding_tax", "net_pay"}
FINANCING = {"amount", "counterparty"}


def test_customer_identifiers_are_declared_pii():
    pii = pii_columns()
    expected = {"first_name", "last_name", "email"}
    assert pii[("sde_bronze", "customers")] == expected
    assert pii[("sde_silver", "slv_customer_versions")] == expected


def test_only_customer_tables_hold_pii():
    assert {table for _, table in pii_columns()} == {"customers", "slv_customer_versions"}


def test_payroll_and_loan_details_are_confidential():
    classified = classified_columns()
    for db, payroll, financing in [
        ("sde_bronze", "erp_payroll_runs", "erp_financing_transactions"),
        ("sde_silver", "slv_payroll_runs", "slv_financing_transactions"),
    ]:
        assert classified[(db, payroll)] == dict.fromkeys(PAYROLL, "confidential")
        assert classified[(db, financing)] == dict.fromkeys(FINANCING, "confidential")


def test_column_tag_changes_add_missing_values():
    add, remove = column_tag_changes(
        {"email": "pii", "net_pay": "confidential"}, {"email": set(), "net_pay": set()}
    )
    assert add == {"pii": ["email"], "confidential": ["net_pay"]}
    assert remove == {}


def test_column_tag_changes_move_and_drop_values():
    on_cols = {"a": {"pii"}, "b": {"confidential"}, "c": {"internal"}, "d": {"pii"}}
    add, remove = column_tag_changes({"a": "confidential", "d": "pii"}, on_cols)
    assert add == {"confidential": ["a"]}
    assert remove == {"pii": ["a"], "confidential": ["b"]}


def test_column_tag_changes_leave_matching_tags_and_unknown_columns_alone():
    add, remove = column_tag_changes({"email": "pii", "gone": "pii"}, {"email": {"pii", "internal"}})
    assert add == {} and remove == {}
