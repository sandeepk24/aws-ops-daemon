"""FastAPI integration example."""

from __future__ import annotations

from fastapi import FastAPI

from bedrock_telemetry import TelemetryContext, get_context
from bedrock_telemetry.hooks.fastapi import bedrock_telemetry_middleware
from bedrock_telemetry.hooks.runtime import telemetry_context_for_runtime

app = FastAPI()
bedrock_telemetry_middleware(app)

# Optional process defaults for ECS/EKS:
_ = telemetry_context_for_runtime(app_id="fastapi-bedrock", environment="prod")


@app.get("/health")
def health() -> dict[str, str]:
    ctx = get_context()
    return {
        "status": "ok",
        "app_id": ctx.app_id or "",
        "session_id": ctx.session_id or "",
        # user_id is already pseudonymized if provided via X-User-Id
        "user_id": ctx.user_id or "",
    }


@app.post("/invoke")
def invoke() -> dict[str, str]:
    # Application code can read bound context and pass a wrapped Bedrock client.
    ctx = get_context()
    return {"bound_app_id": ctx.app_id or "", "note": "use instrument_bedrock_runtime(client)"}
