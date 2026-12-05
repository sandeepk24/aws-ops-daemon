from aws_ops_daemon.inventory.graph import DependencyGraphBuilder
from aws_ops_daemon.inventory.models import (
    InventoryResource,
    RelationshipConfidence,
    RelationshipType,
    ResourceKind,
)


def test_graph_marks_confirmed_and_inferred_edges() -> None:
    agent = InventoryResource(
        resource_id="bedrock_agent:111122223333:us-east-1:agent-1",
        kind=ResourceKind.BEDROCK_AGENT,
        account_id="111122223333",
        account_name="shared",
        region="us-east-1",
        service="bedrock-agent",
        tags={"Application": "checkout"},
        attributes={"foundation_model": "anthropic.claude-3-haiku-20240307-v1:0", "agent_id": "agent-1"},
    )
    kb = InventoryResource(
        resource_id="knowledge_base:111122223333:us-east-1:kb-1",
        kind=ResourceKind.KNOWLEDGE_BASE,
        account_id="111122223333",
        account_name="shared",
        region="us-east-1",
        service="bedrock-agent",
        capabilities={"embedding_model_arn": "arn:aws:bedrock:us-east-1::foundation-model/amazon.titan-embed"},
        attributes={
            "knowledge_base_id": "kb-1",
            "storage_configuration": {
                "type": "OPENSEARCH_SERVERLESS",
                "opensearchServerlessConfiguration": {
                    "collectionArn": "arn:aws:aoss:us-east-1:111122223333:collection/abc"
                },
            },
        },
    )
    version = InventoryResource(
        resource_id="bedrock_agent_version:111122223333:us-east-1:agent-1:1",
        kind=ResourceKind.BEDROCK_AGENT_VERSION,
        account_id="111122223333",
        account_name="shared",
        region="us-east-1",
        service="bedrock-agent",
        attributes={
            "agent_id": "agent-1",
            "agent_version": "1",
            "attached_knowledge_bases": [{"knowledge_base_id": "kb-1"}],
        },
    )
    data_source = InventoryResource(
        resource_id="data_source:111122223333:us-east-1:kb-1:ds-1",
        kind=ResourceKind.DATA_SOURCE,
        account_id="111122223333",
        account_name="shared",
        region="us-east-1",
        service="bedrock-agent",
        attributes={
            "knowledge_base_id": "kb-1",
            "data_source_id": "ds-1",
            "s3_bucket_arn": "arn:aws:s3:::docs-bucket",
            "s3_inclusion_prefixes": ["kb/"],
        },
    )

    resources, edges = DependencyGraphBuilder().build([agent, kb, version, data_source])

    assert any(resource.kind == ResourceKind.APPLICATION for resource in resources)
    confirmed = [edge for edge in edges if edge.confidence == RelationshipConfidence.CONFIRMED]
    inferred = [edge for edge in edges if edge.confidence == RelationshipConfidence.INFERRED]
    assert confirmed
    assert inferred
    assert any(edge.relationship_type == RelationshipType.ATTACHED_KNOWLEDGE_BASE for edge in confirmed)
    assert any(edge.relationship_type == RelationshipType.OWNED_BY_APPLICATION for edge in inferred)
    assert any(edge.relationship_type == RelationshipType.READS_FROM_S3 for edge in confirmed)
