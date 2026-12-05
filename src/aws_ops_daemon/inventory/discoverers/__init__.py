"""Resource discoverers for AWS AI inventory."""

from aws_ops_daemon.inventory.discoverers.regional import discover_region_inventory

__all__ = ["discover_region_inventory"]
