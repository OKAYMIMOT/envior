# Local Qwen Inference Adapter (PR IA-06)

ENVIOR connects to local Qwen inference runtimes through the replaceable `LocalInferenceAdapter` protocol (`workers/intelligence/qwen_inference_adapter.py`), with `OllamaQwenAdapter` as the initial Ollama-backed implementation.

## Environment Configuration

No hardcoded model endpoints are required in application code. Configure via environment variables or `LocalInferenceConfig`:

| Variable | Default | Description |
| --- | --- | --- |
| `OLLAMA_HOST` | `http://localhost:11434` | Base URL of the local Ollama runtime (also falls back to `ENVIOR_LOCAL_INFERENCE_URL`). |
| `ENVIOR_LOCAL_MODEL` | `qwen2.5-coder:14b` | Default local Qwen model identifier. |
| `ENVIOR_LOCAL_TIMEOUT_S` | `60` | Default HTTP timeout in seconds for local inference requests. |
| `ENVIOR_DISABLE_LOCAL` | unset | Set to `1` to disable local inference in `ModelGateway.from_env()`. |

## Capabilities

- **Model discovery:** `adapter.discover_models(qwen_only=True)` queries `/api/tags` and classifies Qwen-family models.
- **Health checks:** `adapter.health_check()` reports actual runtime reachability, latency, and installed Qwen models.
- **Model availability reporting:** `adapter.report_model_availability(requested_models=[...])` distinguishes configured models from runtime-present models.
- **Synchronous inference:** `adapter.infer(InferenceRequest(...))` returns normalized `InferenceResponse`.
- **Streaming:** `adapter.stream(InferenceRequest(...))` yields `StreamChunk` objects from NDJSON `/api/generate` streams.
- **Structured outputs:** `adapter.infer_structured(prompt, response_schema=...)` passes `"json"` or a JSON Schema dict to Ollama `format` and validates JSON output.
- **Cancellation & timeouts:** Pass `CancellationToken` and per-request `timeout_seconds` to `infer()` or `stream()`.
- **Normalized errors:** All provider/network/schema/cancellation failures raise `LocalInferenceException` with a structured `InferenceError` (`InferenceErrorCode`).
- **Gateway integration:** `ModelGateway.from_env()` and `ModelGateway(local_adapter=adapter)` route local Qwen calls through the existing `ModelGateway` without changing agent implementations.
