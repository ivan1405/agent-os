"""Events the marketplace worker consumes (manifest `events.consumes`)."""

CONSUMER = "marketplace"
REGISTRY_EVENTS = (
    "agent.registered.v1",
    "agent.updated.v1",
    "agent.version.published.v1",
    "agent.version.withdrawn.v1",
)
APPROVAL_DECIDED = "approval.decided.v1"
CONSUMED_EVENTS = (*REGISTRY_EVENTS, APPROVAL_DECIDED)
