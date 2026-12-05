"""Collectors for AI storage optimization telemetry."""

from aws_ops_daemon.storage_opt.sources.s3_buckets import S3BucketMetadataCollector
from aws_ops_daemon.storage_opt.sources.s3_inventory import S3InventoryCollector
from aws_ops_daemon.storage_opt.sources.s3_metrics import S3CloudWatchMetricsCollector
from aws_ops_daemon.storage_opt.sources.storage_lens import StorageLensCollector

__all__ = [
    "S3BucketMetadataCollector",
    "S3CloudWatchMetricsCollector",
    "S3InventoryCollector",
    "StorageLensCollector",
]
