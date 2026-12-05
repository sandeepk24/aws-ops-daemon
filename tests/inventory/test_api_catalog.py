from aws_ops_daemon.inventory.api_catalog import (
    assert_operation_allowed,
    validate_inventory_api_catalog,
)
from aws_ops_daemon.inventory.iam_policy import generate_least_privilege_policy


def test_inventory_api_catalog_validates_against_botocore() -> None:
    catalog = validate_inventory_api_catalog()
    assert catalog
    assert all(entry.operation for entry in catalog)


def test_mutating_operations_are_rejected() -> None:
    try:
        assert_operation_allowed("bedrock", "CreateGuardrail")
        raised = False
    except PermissionError:
        raised = True
    assert raised


def test_least_privilege_policy_contains_only_catalog_actions() -> None:
    catalog = validate_inventory_api_catalog()
    policy = generate_least_privilege_policy(
        role_arns=["arn:aws:iam::111122223333:role/aws-ops-daemon-readonly"]
    )
    actions = set(policy["Statement"][0]["Action"])
    expected = {entry.iam_action for entry in catalog if entry.operation != "AssumeRole"}
    assert actions == expected
    assert policy["Statement"][1]["Action"] == ["sts:AssumeRole"]
