# Model Gateway

Provider-neutral inference for `runtime`. One internal route turns a completion request into
exactly one provider call and returns normalized output, usage and errors. It is a separate
image with its own Compose profile and entitlement (`model-gateway`); only runtime calls it, and
runtime declares it as a required dependency, so enable both profiles together.

- `local` (default): deterministic, no keys, no network. Models `deterministic`, `sim-small`
  and `sim-large`.
  Every response is `simulated: true`; text contains fingerprints of the instructions and input,
  never the text itself. Tokens are estimated as `ceil(characters / 4)`.
- `openai`: Responses API (`POST /v1/responses`, `store: false`).
- `anthropic`: Messages API (`POST /v1/messages`, `anthropic-version: 2026-10-21`; sampling
  parameters are not sent because that version rejects them).

The gateway never retries, never publishes events and never logs prompts, outputs, tool
arguments or provider error messages. Errors say whether the provider may have processed the
request (`provider.outcome`: `not_processed` or `unknown`) so runtime never retries blindly.

Contract: [`contracts/http/model-gateway/v1/openapi.yaml`](../contracts/http/model-gateway/v1/openapi.yaml).

## Configuration

| Variable | Default | Meaning |
| --- | --- | --- |
| `AGENTOS_MODEL_GATEWAY_LIVE_PROVIDERS` | empty | Comma list of `openai`, `anthropic` to enable |
| `AGENTOS_PROVIDER_KEYS_DIR` | `AGENTOS_SECRETS_DIR` | Directory with `openai_api_key` / `anthropic_api_key` files |
| `AGENTOS_OPENAI_MODELS`, `AGENTOS_ANTHROPIC_MODELS` | any | Optional comma allowlists |
| `AGENTOS_OPENAI_BASE_URL`, `AGENTOS_ANTHROPIC_BASE_URL` | official | For tests/proxies |

Keys are never read from environment variables. A live provider that is enabled without its key
file stops startup.

## Develop

```bash
uv run ruff format --check . && uv run ruff check . && uv run mypy src && uv run pytest
```

Adapter tests use synthetic HTTP responses (no network). `tests/integration` starts the real CLI
(`agentos-model-gateway api`) against a fake identity/licensing server.
