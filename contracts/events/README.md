# Event contracts

Each event type lives in `<type>/v<major>/schema.json` with at least one
example under `examples/`. Every event is wrapped in the
[envelope](envelope/v1/schema.json) and published on JetStream stream `EVENTS`
to subject `events.<type>.v<major>`.

| Event | Owner (only publisher) | Consumers |
| --- | --- | --- |
| `agent.registered.v1` | registry | marketplace, observability |
| `agent.version.published.v1` | registry | marketplace, evaluations, governance, distribution |
| `run.completed.v1` | runtime | observability, evaluations |
| `usage.recorded.v1` | runtime and ingestion | observability, finops |
| `session.imported.v1` | ingestion | observability |
| `usage.attributed.v1` | ingestion | observability, finops |
| `license.changed.v1` | licensing | api-gateway, finops, evaluations, governance, distribution |
| `evaluation.completed.v1` | evaluations | governance, registry |
| `approval.decided.v1` | governance | registry, marketplace, distribution |

## Rules

- Payloads carry identifiers, counts and metrics. Never prompts, model
  outputs, tool arguments, secrets or raw file paths.
- Money is a decimal string in `USD`; token counts are integers.
- Producers write events to a transactional outbox in their own database and a
  relay publishes them. The envelope `id` is the `Nats-Msg-Id` header.
- Consumers use one durable pull consumer named after their module id, record
  processed event ids in an inbox table, and treat redelivery as normal.
- Additive optional fields keep the major version. Removing or changing a field
  needs a new `v<major>` directory and a period where both are published.
- Broker users may publish only the subjects their manifest lists under
  `events.publishes`.
