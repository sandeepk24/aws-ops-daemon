from bedrock_telemetry.context import TelemetryContext, get_context
from bedrock_telemetry.hooks.agentcore import wrap_agentcore_handler, wrap_retrieval, wrap_tool
from bedrock_telemetry.hooks.fastapi import context_from_request_headers
from bedrock_telemetry.hooks.runtime import detect_runtime_attributes, telemetry_context_for_runtime
from bedrock_telemetry.hooks.strands import instrument_strands_agent, wrap_model_invoke


def test_runtime_detection_ecs_eks() -> None:
    ecs = detect_runtime_attributes({"ECS_CONTAINER_METADATA_URI_V4": "http://169", "AWS_REGION": "us-east-1"})
    assert ecs["cloud.platform"] == "aws_ecs"
    eks = detect_runtime_attributes({"KUBERNETES_SERVICE_HOST": "1.2.3.4", "HOSTNAME": "pod-a"})
    assert eks["cloud.platform"] == "aws_eks"
    assert eks["k8s.pod.name"] == "pod-a"


def test_fastapi_header_context_pseudonymizes_user() -> None:
    headers = {
        "x-app-id": "web",
        "x-user-id": "person@example.com",
        "authorization": "Bearer secret",
        "x-session-id": "s1",
    }
    ctx = context_from_request_headers(headers, base=TelemetryContext(environment="staging"))
    assert ctx.app_id == "web"
    assert ctx.user_id.startswith("pseudo:")
    assert ctx.session_id == "s1"
    assert ctx.environment == "staging"


def test_strands_and_agentcore_wrappers() -> None:
    calls: list[str] = []

    def model_invoke(**kwargs):  # noqa: ANN003
        calls.append("model")
        return {"ok": True}

    wrapped = wrap_model_invoke(model_invoke, context=TelemetryContext(agent_id="a1"))
    assert wrapped(model_id="m1") == {"ok": True}
    assert calls == ["model"]

    class Agent:
        def __init__(self) -> None:
            self.invoke_model = model_invoke

        def run(self, prompt: str) -> str:
            self.invoke_model(model_id="m1")
            return f"done:{prompt}"

    agent = Agent()
    instrument_strands_agent(agent, context=TelemetryContext(agent_id="agent-x"))
    assert agent.run("hi") == "done:hi"

    def handler(event):  # noqa: ANN001
        return {"event": event}

    assert wrap_agentcore_handler(handler, context=TelemetryContext(agent_id="ac"))({"a": 1}) == {"event": {"a": 1}}
    assert wrap_retrieval(lambda: ["doc"], name="kb")() == ["doc"]
    assert wrap_tool(lambda x: x + 1, tool_name="add")(2) == 3

    ctx = telemetry_context_for_runtime(
        app_id="svc",
        environment="prod",
        environ={"AWS_REGION": "us-west-2", "ECS_CONTAINER_METADATA_URI": "x"},
    )
    assert ctx.app_id == "svc"
    assert ctx.extra.get("cloud.platform") == "aws_ecs"
    assert ctx.extra.get("cloud.region") == "us-west-2"
    _ = get_context()
