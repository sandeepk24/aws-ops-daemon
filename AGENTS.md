# AGENTS

## Purpose

This repository hosts a scaffold for `aws-ops-daemon`, an AWS AI Lens platform with modular collectors, analytics, recommendations, API, CLI, and frontend layers.

## Guardrails

- Keep collectors read-only unless an explicit future requirement introduces safe write paths.
- Never add static AWS credential fields to config models or examples.
- Prefer typed interfaces over dictionary-based data passing.
- Preserve explicit missing-data states instead of implicit `None` fallbacks.
- Keep Bedrock and other AI invocations behind explicit feature flags.

## Working Conventions

- Add tests for new core logic and validation behavior.
- Keep AWS-facing code behind service abstractions.
- Treat collector implementations as separate from collector contracts and registries.
