"""AgentCore runtime integration example."""

from __future__ import annotations

from bedrock_telemetry import TelemetryContext
from bedrock_telemetry.hooks.agentcore import (
    instrument_agentcore_bedrock_client,
    wrap_agentcore_handler,
    wrap_retrieval,
    wrap_tool,
)


def retrieve_docs(query: str) -> list[str]:
    return [f"doc:{query}"]


def call_tool(name: str) -> str:
    return f"tool:{name}"


def handler(event: dict) -> dict:
    docs = retrieve_docs(event.get("q", ""))
    tool = call_tool("lookup")
    return {"docs": docs, "tool": tool}


def main() -> None:
    ctx = TelemetryContext(
        app_id="agentcore-runtime",
        environment="prod",
        agent_id="ac-agent-1",
        tenant_id="t-1",
        session_id="sess-9",
    )
    # If you hold a bedrock-runtime client inside AgentCore, wrap it:
    # client = instrument_agentcore_bedrock_client(boto3.client("bedrock-runtime"), context=ctx)

    global retrieve_docs, call_tool
    retrieve_docs = wrap_retrieval(retrieve_docs, name="agentcore.retrieval")
    call_tool = wrap_tool(call_tool, tool_name="lookup")
    entry = wrap_agentcore_handler(handler, context=ctx)
    print(entry({"q": "refund policy"}))
    _ = instrument_agentcore_bedrock_client


if __name__ == "__main__":
    main()
