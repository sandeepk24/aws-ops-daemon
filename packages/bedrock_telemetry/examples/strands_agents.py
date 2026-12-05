"""Strands Agents integration example (duck-typed; Strands optional)."""

from __future__ import annotations

from bedrock_telemetry import TelemetryContext
from bedrock_telemetry.hooks.strands import instrument_strands_agent


class ExampleStrandsLikeAgent:
    """Stand-in for a Strands agent object with invoke_model + run."""

    def invoke_model(self, **kwargs):  # noqa: ANN003
        return {"text": "ok", "model_id": kwargs.get("model_id")}

    def run(self, prompt: str) -> dict:
        result = self.invoke_model(model_id="anthropic.claude-3-haiku-20240307-v1:0")
        return {"prompt": prompt, "result": result}


def main() -> None:
    agent = ExampleStrandsLikeAgent()
    instrument_strands_agent(
        agent,
        context=TelemetryContext(
            app_id="support-bot",
            environment="staging",
            agent_id="strands-support",
            prompt_template_id="support-triage",
            prompt_version="v1",
        ),
    )
    print(agent.run("reset password flow"))


if __name__ == "__main__":
    main()
