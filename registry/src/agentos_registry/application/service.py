"""Registry use cases. HTTP routes call these; persistence and events go through ports."""

import hashlib
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from agentos_registry.application.cursors import Cursors
from agentos_registry.application.errors import (
    AGENT_NOT_FOUND,
    BadRequest,
    Conflict,
    Forbidden,
    Invalid,
    NotFound,
    PreconditionFailed,
)
from agentos_registry.application.ports import (
    AgentBundle,
    AgentFilters,
    DomainEvent,
    Repository,
    UnitOfWork,
)
from agentos_registry.domain.access import Decision, Reason, decide, latest_published
from agentos_registry.domain.agent_card import CardValidationError, parse_agent_card
from agentos_registry.domain.lifecycle import can_transition
from agentos_registry.domain.model import (
    AccessAction,
    Actor,
    Agent,
    AgentKind,
    CardImport,
    Grant,
    GrantPermission,
    ImportStatus,
    Lifecycle,
    Provenance,
    ProvenanceSource,
    Role,
    Version,
    VersionStatus,
    Visibility,
)
from agentos_registry.domain.similarity import (
    DuplicateCluster,
    SimilarAgent,
    find_duplicate_clusters,
    find_similar,
)
from agentos_registry.domain.snapshot import build_snapshot, canonical_json, digest
from agentos_registry.domain.text import clean_text, http_url_issue

MAX_INPUT_SCHEMA_BYTES = 32 * 1024
INTERNAL_VERSION_LIMIT = 100
UNTRUSTED_CARD_FIELDS = ("name", "description", "provider", "capabilities", "tags")
_CLOUD_PROVIDERS = {
    "openai": "OpenAI",
    "anthropic": "Anthropic",
    "github_copilot": "GitHub Copilot",
    "copilot_studio": "Copilot Studio",
}
_UPDATE_CHANGE = {
    "name": "name",
    "description": "description",
    "owner_id": "owner",
    "team": "team",
    "tags": "tags",
    "capabilities": "capabilities",
    "provider": "provider",
    "protocol": "endpoint",
    "endpoint_url": "endpoint",
    "visibility": "visibility",
    "lifecycle": "lifecycle",
}
_CONVERT: dict[str, Callable[[Any], Any]] = {
    "visibility": Visibility,
    "lifecycle": Lifecycle,
    "tags": list,
    "capabilities": list,
}
EXTERNAL_ONLY_FIELDS = ("provider", "protocol", "endpoint_url")
IDEMPOTENCY_CONFLICT = "This Idempotency-Key was already used with a different request."


def _identity(value: Any) -> Any:
    return value


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _request_hash(payload: Any) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode()).hexdigest()


def event_kind(kind: AgentKind) -> str:
    """agent.*.v1 events distinguish native from external; partner agents are external."""
    return "native" if kind is AgentKind.NATIVE else "external"


@dataclass(frozen=True, slots=True)
class Page[T]:
    items: list[T]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class AgentView:
    agent: Agent
    permission: GrantPermission | None


class RegistryService:
    def __init__(
        self, uow: UnitOfWork, cursors: Cursors, clock: Callable[[], datetime] = _utcnow
    ) -> None:
        self._uow = uow
        self._cursors = cursors
        self._clock = clock

    # ---- helpers -------------------------------------------------------------------------

    async def _load(
        self, repo: Repository, actor: Actor, agent_id: UUID, *, lock: bool = False
    ) -> tuple[Agent, GrantPermission | None]:
        agent = await repo.get_agent(actor.tenant_id, agent_id, lock=lock)
        if agent is None:
            raise NotFound(AGENT_NOT_FOUND)
        permissions = await repo.permissions(actor.tenant_id, actor.user_id, [agent.id])
        return agent, permissions.get(agent.id)

    async def _authorize(
        self, repo: Repository, actor: Actor, agent_id: UUID, action: AccessAction, *, lock: bool
    ) -> tuple[Agent, GrantPermission | None]:
        agent, permission = await self._load(repo, actor, agent_id, lock=lock)
        grants = await repo.grants(actor.tenant_id, agent.id)
        decision = decide(agent, grants, [], actor, action)
        self._raise_for(decision)
        return agent, permission

    @staticmethod
    def _raise_for(decision: Decision) -> None:
        if decision.allowed:
            return
        if decision.hidden:
            raise NotFound(AGENT_NOT_FOUND)
        if decision.reason is Reason.AGENT_RETIRED:
            raise Conflict("Retired agents cannot publish new versions.")
        raise Forbidden("You do not have permission to change this agent.")

    async def _replay(
        self, repo: Repository, tenant_id: UUID, scope: str, key: str | None, request_hash: str
    ) -> tuple[UUID, int | None] | None:
        if key is None:
            return None
        record = await repo.reserve_idempotency(tenant_id, scope, key, request_hash)
        if record is None:
            return None
        if record.request_hash != request_hash or record.resource_id is None:
            raise Conflict(IDEMPOTENCY_CONFLICT)
        return record.resource_id, record.resource_version

    async def _complete(
        self,
        repo: Repository,
        tenant_id: UUID,
        scope: str,
        key: str | None,
        resource_id: UUID,
        resource_version: int | None = None,
    ) -> None:
        if key is not None:
            await repo.complete_idempotency(tenant_id, scope, key, resource_id, resource_version)

    def _new_agent(
        self,
        *,
        tenant_id: UUID,
        kind: AgentKind,
        name: str,
        description: str,
        owner_id: UUID,
        provenance: Provenance,
        visibility: Visibility,
        lifecycle: Lifecycle,
        team: str | None = None,
        tags: list[str] | None = None,
        capabilities: list[str] | None = None,
        provider: str | None = None,
        protocol: str | None = None,
        endpoint_url: str | None = None,
    ) -> Agent:
        now = self._clock()
        return Agent(
            id=uuid4(),
            tenant_id=tenant_id,
            kind=kind,
            name=name,
            description=description,
            owner_id=owner_id,
            team=team,
            tags=list(tags or []),
            capabilities=list(capabilities or []),
            provider=provider,
            protocol=protocol,
            endpoint_url=endpoint_url,
            visibility=visibility,
            lifecycle=lifecycle,
            provenance=provenance,
            revision=1,
            latest_version=None,
            created_at=now,
            updated_at=now,
        )

    async def _insert_agent(self, repo: Repository, agent: Agent) -> None:
        if await repo.name_taken(agent.tenant_id, agent.name):
            raise Conflict("An agent with this name already exists in this workspace.")
        await repo.insert_agent(agent)
        await repo.emit(
            DomainEvent(
                "agent.registered.v1",
                agent.tenant_id,
                {
                    "agent_id": str(agent.id),
                    "kind": event_kind(agent.kind),
                    "owner_id": str(agent.owner_id),
                    "name": agent.name,
                    "protocol": agent.protocol,
                },
            )
        )

    async def _append_version(
        self,
        repo: Repository,
        agent: Agent,
        snapshot: dict[str, Any],
        source: ProvenanceSource,
        published_by: UUID,
        source_ref: dict[str, Any] | None = None,
    ) -> Version:
        input_schema = snapshot.get("input_schema")
        if input_schema is not None and len(canonical_json(input_schema)) > MAX_INPUT_SCHEMA_BYTES:
            raise Invalid(
                "The input schema is too large.",
                [{"field": "input_schema", "issue": "must be at most 32 KiB"}],
            )
        existing = await repo.versions(agent.tenant_id, agent.id, limit=1)
        number = existing[0].version + 1 if existing else 1
        now = self._clock()
        version = Version(
            tenant_id=agent.tenant_id,
            agent_id=agent.id,
            version=number,
            status=VersionStatus.PUBLISHED,
            digest=digest(snapshot),
            source=source,
            snapshot=snapshot,
            published_by=published_by,
            published_at=now,
            source_ref=source_ref,
        )
        await repo.insert_version(version)
        agent.latest_version = number
        if agent.lifecycle is Lifecycle.DRAFT:
            agent.lifecycle = Lifecycle.ACTIVE
        agent.revision += 1
        agent.updated_at = now
        await repo.save_agent(agent)
        await repo.emit(
            DomainEvent(
                "agent.version.published.v1",
                agent.tenant_id,
                {
                    "agent_id": str(agent.id),
                    "version": number,
                    "digest": version.digest,
                    "kind": event_kind(agent.kind),
                    "published_by": str(published_by),
                },
            )
        )
        return version

    async def _emit_updated(
        self, repo: Repository, agent: Agent, changes: list[str], updated_by: UUID
    ) -> None:
        await repo.emit(
            DomainEvent(
                "agent.updated.v1",
                agent.tenant_id,
                {
                    "agent_id": str(agent.id),
                    "revision": agent.revision,
                    "changes": changes,
                    "visibility": agent.visibility.value,
                    "lifecycle": agent.lifecycle.value,
                    "updated_by": str(updated_by),
                },
            )
        )

    def _position(self, scope: str, cursor: str | None) -> tuple[datetime, UUID] | None:
        if cursor is None:
            return None
        position = self._cursors.decode(scope, cursor)
        try:
            return datetime.fromisoformat(position[0]), UUID(position[1])
        except (IndexError, TypeError, ValueError):
            raise BadRequest("The cursor is invalid for this listing.") from None

    def _next(self, scope: str, created_at: datetime, item_id: UUID) -> str:
        return self._cursors.encode(scope, [created_at.isoformat(), str(item_id)])

    @staticmethod
    def _endpoint_issue(field: str, url: str | None) -> None:
        if url is None:
            return
        issue = http_url_issue(url)
        if issue:
            raise Invalid("The endpoint URL is invalid.", [{"field": field, "issue": issue}])

    # ---- agents ----------------------------------------------------------------------------

    async def list_agents(
        self, actor: Actor, filters: AgentFilters, cursor: str | None, limit: int
    ) -> Page[AgentView]:
        scope = f"agents:{actor.tenant_id}:{actor.user_id}"
        after = self._position(scope, cursor)
        async with self._uow() as repo:
            agents = await repo.list_agents(actor, filters, after, limit + 1)
            page = agents[:limit]
            permissions = await repo.permissions(
                actor.tenant_id, actor.user_id, [agent.id for agent in page]
            )
        next_cursor = None
        if len(agents) > limit:
            last = page[-1]
            next_cursor = self._next(scope, last.created_at, last.id)
        return Page([AgentView(agent, permissions.get(agent.id)) for agent in page], next_cursor)

    async def _find_visible_similar(
        self,
        repo: Repository,
        actor: Actor,
        *,
        name: str,
        description: str,
        capabilities: Sequence[str],
        tags: Sequence[str],
        exclude_agent_id: UUID | None,
        limit: int,
    ) -> list[SimilarAgent[AgentView]]:
        candidates = await repo.list_similarity_candidates(actor)
        matches = find_similar(
            name,
            description,
            capabilities,
            tags,
            candidates,
            exclude_id=exclude_agent_id,
            limit=limit,
        )
        permissions = await repo.permissions(
            actor.tenant_id, actor.user_id, [match.agent.id for match in matches]
        )
        return [
            SimilarAgent(
                AgentView(match.agent, permissions.get(match.agent.id)), match.score, match.reasons
            )
            for match in matches
        ]

    async def find_similar_agents(
        self,
        actor: Actor,
        *,
        name: str,
        description: str,
        capabilities: Sequence[str],
        tags: Sequence[str],
        exclude_agent_id: UUID | None = None,
        limit: int = 5,
    ) -> list[SimilarAgent[AgentView]]:
        async with self._uow() as repo:
            return await self._find_visible_similar(
                repo,
                actor,
                name=name,
                description=description,
                capabilities=capabilities,
                tags=tags,
                exclude_agent_id=exclude_agent_id,
                limit=limit,
            )

    async def list_similar_agents(
        self, actor: Actor, agent_id: UUID, *, limit: int = 5
    ) -> list[SimilarAgent[AgentView]]:
        async with self._uow() as repo:
            agent, _ = await self._authorize(repo, actor, agent_id, AccessAction.VIEW, lock=False)
            if agent.kind is AgentKind.ASSISTANT:
                return []
            return await self._find_visible_similar(
                repo,
                actor,
                name=agent.name,
                description=agent.description,
                capabilities=agent.capabilities,
                tags=agent.tags,
                exclude_agent_id=agent.id,
                limit=limit,
            )

    async def list_duplicate_clusters(
        self, actor: Actor, *, limit: int = 20
    ) -> list[DuplicateCluster[AgentView]]:
        async with self._uow() as repo:
            clusters = find_duplicate_clusters(
                await repo.list_similarity_candidates(actor), limit=limit
            )
            permissions = await repo.permissions(
                actor.tenant_id,
                actor.user_id,
                [agent.id for cluster in clusters for agent in cluster.agents],
            )
        return [
            DuplicateCluster(
                cluster.id,
                cluster.score,
                cluster.reasons,
                [AgentView(agent, permissions.get(agent.id)) for agent in cluster.agents],
            )
            for cluster in clusters
        ]

    async def register_agent(
        self, actor: Actor, data: dict[str, Any], key: str | None
    ) -> tuple[AgentView, bool]:
        # Preserve retries of registrations started by the earlier local-import UI.
        hash_data = (
            {**data, "kind": "external"}
            if data["kind"] == "assistant" and key and key.startswith("discovered:")
            else data
        )
        request_hash = _request_hash({"user": str(actor.user_id), "body": hash_data})
        scope = "agents.register"
        async with self._uow() as repo:
            replay = await self._replay(repo, actor.tenant_id, scope, key, request_hash)
            if replay is not None:
                agent, permission = await self._authorize(
                    repo, actor, replay[0], AccessAction.VIEW, lock=False
                )
                return AgentView(agent, permission), False
            self._endpoint_issue("endpoint_url", data.get("endpoint_url"))
            agent = self._new_agent(
                tenant_id=actor.tenant_id,
                kind=AgentKind(data["kind"]),
                name=data["name"],
                description=data["description"],
                owner_id=data.get("owner_id") or actor.user_id,
                provenance=Provenance(ProvenanceSource.MANUAL, actor.user_id),
                visibility=Visibility(data.get("visibility") or Visibility.PRIVATE),
                lifecycle=Lifecycle(data.get("lifecycle") or Lifecycle.ACTIVE),
                team=data.get("team"),
                tags=data.get("tags"),
                capabilities=data.get("capabilities"),
                provider=data.get("provider"),
                protocol=data.get("protocol"),
                endpoint_url=data.get("endpoint_url"),
            )
            await self._insert_agent(repo, agent)
            await self._complete(repo, actor.tenant_id, scope, key, agent.id)
            permissions = await repo.permissions(actor.tenant_id, actor.user_id, [agent.id])
        return AgentView(agent, permissions.get(agent.id)), True

    async def register_cloud_agent(
        self, actor: Actor, data: dict[str, Any]
    ) -> tuple[AgentView, bool]:
        provider = _CLOUD_PROVIDERS[data["provider"]]
        identity = _request_hash([str(actor.user_id), data["provider"], data["external_id"]])
        scope = "agents.register_cloud"
        async with self._uow() as repo:
            replay = await self._replay(repo, actor.tenant_id, scope, identity, identity)
            if replay is not None:
                agent, permission = await self._authorize(
                    repo, actor, replay[0], AccessAction.VIEW, lock=False
                )
                return AgentView(agent, permission), False
            name, name_issues = clean_text(data["name"], 120)
            if not name or "instruction_like_text" in name_issues:
                name = f"{provider} agent"
            if await repo.name_taken(actor.tenant_id, name):
                name = f"{name[:93]} ({provider[:13]} {identity[:8]})"
            description, desc_issues = clean_text(
                data.get("description") or "", 2000, multiline=True
            )
            if not description or "instruction_like_text" in desc_issues:
                description = f"Cloud agent registered from {provider}. Metadata only."
            agent = self._new_agent(
                tenant_id=actor.tenant_id,
                kind=AgentKind.EXTERNAL,
                name=name,
                description=description,
                owner_id=actor.user_id,
                provenance=Provenance(
                    ProvenanceSource.MANUAL,
                    actor.user_id,
                    untrusted_fields=["name", "description"],
                    external_id=data["external_id"],
                ),
                visibility=Visibility.PRIVATE,
                lifecycle=Lifecycle.ACTIVE,
                provider=provider,
            )
            await self._insert_agent(repo, agent)
            model = data.get("model")
            snapshot = build_snapshot(
                instructions=None,
                model={"provider": provider, "name": model, "parameters": {}} if model else None,
                tools=[],
                input_schema=None,
                pricing_ref=None,
                endpoint=None,
                capabilities=[],
                external_version=data.get("updated_at"),
            )
            version = await self._append_version(
                repo, agent, snapshot, ProvenanceSource.MANUAL, actor.user_id
            )
            await self._complete(repo, actor.tenant_id, scope, identity, agent.id, version.version)
        return AgentView(agent, None), True

    async def get_agent(self, actor: Actor, agent_id: UUID) -> AgentView:
        async with self._uow() as repo:
            agent, permission = await self._authorize(
                repo, actor, agent_id, AccessAction.VIEW, lock=False
            )
        return AgentView(agent, permission)

    async def update_agent(
        self, actor: Actor, agent_id: UUID, changes: dict[str, Any], if_match: int | None
    ) -> AgentView:
        async with self._uow() as repo:
            agent, permission = await self._authorize(
                repo, actor, agent_id, AccessAction.MANAGE, lock=True
            )
            if if_match is not None and if_match != agent.revision:
                raise PreconditionFailed("The agent changed since you loaded it. Reload and retry.")
            changed: list[str] = []
            for field, raw in changes.items():
                value: Any = _CONVERT.get(field, _identity)(raw) if raw is not None else None
                if field in EXTERNAL_ONLY_FIELDS and agent.kind is AgentKind.NATIVE:
                    raise Invalid(
                        "Native agents run in Agent OS and have no external endpoint.",
                        [{"field": field, "issue": "not editable for native agents"}],
                    )
                if field == "endpoint_url":
                    self._endpoint_issue(field, value)
                if field == "lifecycle" and not can_transition(agent.lifecycle, value):
                    raise Conflict(
                        f"An agent cannot move from {agent.lifecycle.value} to {value.value}."
                    )
                if field == "name" and value.lower() != agent.name.lower():
                    if await repo.name_taken(agent.tenant_id, value, exclude=agent.id):
                        raise Conflict("An agent with this name already exists in this workspace.")
                if getattr(agent, field) != value:
                    setattr(agent, field, value)
                    if (
                        field in UNTRUSTED_CARD_FIELDS
                        and field in agent.provenance.untrusted_fields
                    ):
                        agent.provenance.untrusted_fields.remove(field)
                    change = _UPDATE_CHANGE[field]
                    if change not in changed:
                        changed.append(change)
            if changed:
                agent.revision += 1
                agent.updated_at = self._clock()
                await repo.save_agent(agent)
                await self._emit_updated(repo, agent, changed, actor.user_id)
            permissions = await repo.permissions(actor.tenant_id, actor.user_id, [agent.id])
        return AgentView(agent, permissions.get(agent.id, permission))

    # ---- versions --------------------------------------------------------------------------

    async def list_versions(
        self, actor: Actor, agent_id: UUID, cursor: str | None, limit: int
    ) -> Page[Version]:
        scope = f"versions:{actor.tenant_id}:{agent_id}"
        before: int | None = None
        if cursor is not None:
            position = self._cursors.decode(scope, cursor)
            if not position or not isinstance(position[0], int):
                raise BadRequest("The cursor is invalid for this listing.")
            before = position[0]
        async with self._uow() as repo:
            await self._authorize(repo, actor, agent_id, AccessAction.VIEW, lock=False)
            versions = await repo.versions(
                actor.tenant_id, agent_id, before=before, limit=limit + 1
            )
        page = versions[:limit]
        next_cursor = (
            self._cursors.encode(scope, [page[-1].version]) if len(versions) > limit else None
        )
        return Page(page, next_cursor)

    async def get_version(self, actor: Actor, agent_id: UUID, number: int) -> Version:
        async with self._uow() as repo:
            await self._authorize(repo, actor, agent_id, AccessAction.VIEW, lock=False)
            version = await repo.get_version(actor.tenant_id, agent_id, number)
        if version is None:
            raise NotFound("Version not found.")
        return version

    async def publish_external_version(
        self, actor: Actor, agent_id: UUID, data: dict[str, Any], key: str | None
    ) -> tuple[Version, bool]:
        request_hash = _request_hash({"user": str(actor.user_id), "body": data})
        scope = f"versions.publish:{agent_id}"
        async with self._uow() as repo:
            replay = await self._replay(repo, actor.tenant_id, scope, key, request_hash)
            if replay is not None and replay[1] is not None:
                await self._authorize(repo, actor, agent_id, AccessAction.VIEW, lock=False)
                existing = await repo.get_version(actor.tenant_id, agent_id, replay[1])
                if existing is not None:
                    return existing, False
            agent, _ = await self._authorize(repo, actor, agent_id, AccessAction.PUBLISH, lock=True)
            if agent.kind is AgentKind.NATIVE:
                raise Conflict("Native agent versions are published from Studio.")
            endpoint = data.get("endpoint")
            if endpoint is None and agent.endpoint_url and agent.protocol:
                endpoint = {
                    "url": agent.endpoint_url,
                    "protocol": agent.protocol,
                    "protocol_binding": None,
                    "protocol_version": None,
                }
            if endpoint is not None:
                self._endpoint_issue("endpoint.url", endpoint["url"])
            capabilities = data.get("capabilities")
            snapshot = build_snapshot(
                instructions=None,
                model=data.get("model"),
                tools=data.get("tools") or [],
                input_schema=data.get("input_schema"),
                pricing_ref=data.get("pricing_ref"),
                endpoint=endpoint,
                capabilities=agent.capabilities if capabilities is None else capabilities,
                external_version=data.get("external_version"),
            )
            source = (
                ProvenanceSource.A2A_CARD
                if agent.provenance.source is ProvenanceSource.A2A_CARD
                else ProvenanceSource.MANUAL
            )
            version = await self._append_version(repo, agent, snapshot, source, actor.user_id)
            await self._complete(repo, actor.tenant_id, scope, key, agent.id, version.version)
        return version, True

    async def withdraw_version(
        self, actor: Actor, agent_id: UUID, number: int, reason: str | None
    ) -> Version:
        async with self._uow() as repo:
            agent, _ = await self._authorize(repo, actor, agent_id, AccessAction.MANAGE, lock=True)
            version = await repo.get_version(actor.tenant_id, agent_id, number)
            if version is None:
                raise NotFound("Version not found.")
            if version.status is VersionStatus.WITHDRAWN:
                return version
            now = self._clock()
            version.status = VersionStatus.WITHDRAWN
            version.withdrawn_at = now
            version.withdrawn_by = actor.user_id
            version.withdraw_reason = clean_text(reason, 200)[0] if reason else None
            await repo.save_version(version)
            latest = latest_published(await repo.versions(actor.tenant_id, agent_id))
            agent.latest_version = latest.version if latest else None
            agent.revision += 1
            agent.updated_at = now
            await repo.save_agent(agent)
            await repo.emit(
                DomainEvent(
                    "agent.version.withdrawn.v1",
                    agent.tenant_id,
                    {
                        "agent_id": str(agent.id),
                        "version": version.version,
                        "digest": version.digest,
                        "withdrawn_by": str(actor.user_id),
                        "revision": agent.revision,
                    },
                )
            )
        return version

    # ---- grants ----------------------------------------------------------------------------

    async def list_grants(self, actor: Actor, agent_id: UUID) -> list[Grant]:
        async with self._uow() as repo:
            await self._authorize(repo, actor, agent_id, AccessAction.VIEW, lock=False)
            return await repo.grants(actor.tenant_id, agent_id)

    async def put_grant(
        self, actor: Actor, agent_id: UUID, user_id: UUID, permission: GrantPermission
    ) -> Grant:
        async with self._uow() as repo:
            agent, _ = await self._authorize(repo, actor, agent_id, AccessAction.MANAGE, lock=True)
            current = next(
                (g for g in await repo.grants(actor.tenant_id, agent_id) if g.user_id == user_id),
                None,
            )
            if current is not None and current.permission is permission:
                return current
            grant = Grant(agent.id, user_id, permission, actor.user_id, self._clock())
            await repo.put_grant(actor.tenant_id, grant)
            agent.revision += 1
            agent.updated_at = grant.granted_at
            await repo.save_agent(agent)
            await self._emit_updated(repo, agent, ["grants"], actor.user_id)
        return grant

    async def delete_grant(self, actor: Actor, agent_id: UUID, user_id: UUID) -> None:
        async with self._uow() as repo:
            agent, _ = await self._authorize(repo, actor, agent_id, AccessAction.MANAGE, lock=True)
            if await repo.delete_grant(actor.tenant_id, agent_id, user_id):
                agent.revision += 1
                agent.updated_at = self._clock()
                await repo.save_agent(agent)
                await self._emit_updated(repo, agent, ["grants"], actor.user_id)

    # ---- A2A imports -----------------------------------------------------------------------

    async def upload_card(self, actor: Actor, raw: bytes) -> CardImport:
        try:
            parsed = parse_agent_card(raw)
        except CardValidationError as exc:
            raise Invalid("The Agent Card is invalid.", exc.details) from exc
        item = CardImport(
            id=uuid4(),
            tenant_id=actor.tenant_id,
            status=ImportStatus.PENDING_REVIEW,
            card_digest=parsed.digest,
            proposal=parsed.proposal,
            warnings=parsed.warnings,
            created_by=actor.user_id,
            created_at=self._clock(),
        )
        async with self._uow() as repo:
            await repo.insert_import(item)
        return item

    async def list_imports(
        self, actor: Actor, status: ImportStatus | None, cursor: str | None, limit: int
    ) -> Page[CardImport]:
        scope = f"imports:{actor.tenant_id}:{status or '*'}"
        after = self._position(scope, cursor)
        async with self._uow() as repo:
            items = await repo.list_imports(actor.tenant_id, status, after, limit + 1)
        page = items[:limit]
        next_cursor = (
            self._next(scope, page[-1].created_at, page[-1].id) if len(items) > limit else None
        )
        return Page(page, next_cursor)

    async def get_import(self, actor: Actor, import_id: UUID) -> CardImport:
        async with self._uow() as repo:
            item = await repo.get_import(actor.tenant_id, import_id)
        if item is None:
            raise NotFound("Import not found.")
        return item

    async def approve_import(
        self, actor: Actor, import_id: UUID, approval: dict[str, Any]
    ) -> tuple[CardImport, AgentView]:
        async with self._uow() as repo:
            item = await repo.get_import(actor.tenant_id, import_id, lock=True)
            if item is None:
                raise NotFound("Import not found.")
            if item.status is not ImportStatus.PENDING_REVIEW:
                raise Conflict(f"This import is already {item.status.value}.")
            proposal = item.proposal
            overridden = {
                name for name in ("name", "description", "tags") if approval.get(name) is not None
            }
            untrusted = [
                name
                for name in UNTRUSTED_CARD_FIELDS
                if name not in overridden and (name != "provider" or proposal.get("provider"))
            ]
            endpoint = proposal["endpoint"]
            agent = self._new_agent(
                tenant_id=actor.tenant_id,
                kind=AgentKind(approval.get("kind") or AgentKind.EXTERNAL),
                name=approval.get("name") or proposal["name"],
                description=approval.get("description") or proposal["description"],
                owner_id=approval.get("owner_id") or actor.user_id,
                provenance=Provenance(
                    ProvenanceSource.A2A_CARD,
                    actor.user_id,
                    import_id=item.id,
                    card_digest=item.card_digest,
                    untrusted_fields=untrusted,
                ),
                visibility=Visibility(approval.get("visibility") or Visibility.PRIVATE),
                lifecycle=Lifecycle.ACTIVE,
                team=approval.get("team"),
                tags=approval.get("tags") if approval.get("tags") is not None else proposal["tags"],
                capabilities=proposal["capabilities"],
                provider=proposal.get("provider"),
                protocol="a2a",
                endpoint_url=endpoint["url"] if endpoint else None,
            )
            if not agent.description:
                raise Invalid(
                    "A description is required.",
                    [{"field": "description", "issue": "must not be empty"}],
                )
            await self._insert_agent(repo, agent)
            if approval.get("publish_version", True):
                snapshot = build_snapshot(
                    instructions=None,
                    model=None,
                    tools=[],
                    input_schema=None,
                    pricing_ref=None,
                    endpoint=endpoint,
                    capabilities=proposal["capabilities"],
                    external_version=proposal.get("external_version") or None,
                )
                await self._append_version(
                    repo, agent, snapshot, ProvenanceSource.A2A_CARD, actor.user_id
                )
            item.status = ImportStatus.REGISTERED
            item.decided_by = actor.user_id
            item.decided_at = self._clock()
            item.agent_id = agent.id
            await repo.save_import(item)
            permissions = await repo.permissions(actor.tenant_id, actor.user_id, [agent.id])
        return item, AgentView(agent, permissions.get(agent.id))

    async def reject_import(self, actor: Actor, import_id: UUID) -> CardImport:
        async with self._uow() as repo:
            item = await repo.get_import(actor.tenant_id, import_id, lock=True)
            if item is None:
                raise NotFound("Import not found.")
            if item.status is not ImportStatus.PENDING_REVIEW:
                raise Conflict(f"This import is already {item.status.value}.")
            item.status = ImportStatus.REJECTED
            item.decided_by = actor.user_id
            item.decided_at = self._clock()
            await repo.save_import(item)
        return item

    # ---- internal (service-authenticated) ----------------------------------------------------

    async def _bundle(self, repo: Repository, tenant_id: UUID, agent_id: UUID) -> AgentBundle:
        agent = await repo.get_agent(tenant_id, agent_id)
        if agent is None:
            raise NotFound(AGENT_NOT_FOUND)
        return AgentBundle(
            agent,
            await repo.grants(tenant_id, agent_id),
            await repo.versions(tenant_id, agent_id, limit=INTERNAL_VERSION_LIMIT),
        )

    async def create_native_agent(self, data: dict[str, Any], key: str) -> tuple[AgentBundle, bool]:
        tenant_id: UUID = data["tenant_id"]
        scope = "agents.native"
        async with self._uow() as repo:
            replay = await self._replay(repo, tenant_id, scope, key, _request_hash(data))
            if replay is not None:
                return await self._bundle(repo, tenant_id, replay[0]), False
            agent = self._new_agent(
                tenant_id=tenant_id,
                kind=AgentKind.NATIVE,
                name=data["name"],
                description=data["description"],
                owner_id=data["owner_id"],
                provenance=Provenance(ProvenanceSource.STUDIO, data["created_by"]),
                visibility=Visibility(data.get("visibility") or Visibility.PRIVATE),
                lifecycle=Lifecycle.DRAFT,
                team=data.get("team"),
                tags=data.get("tags"),
                capabilities=data.get("capabilities"),
            )
            await self._insert_agent(repo, agent)
            await self._complete(repo, tenant_id, scope, key, agent.id)
        return AgentBundle(agent), True

    async def get_internal_agent(self, tenant_id: UUID, agent_id: UUID) -> AgentBundle:
        async with self._uow() as repo:
            return await self._bundle(repo, tenant_id, agent_id)

    async def create_native_version(
        self, agent_id: UUID, data: dict[str, Any], key: str
    ) -> tuple[Version, AgentKind, bool]:
        tenant_id: UUID = data["tenant_id"]
        scope = f"versions.native:{agent_id}"
        async with self._uow() as repo:
            replay = await self._replay(repo, tenant_id, scope, key, _request_hash(data))
            if replay is not None and replay[1] is not None:
                existing = await repo.get_version(tenant_id, agent_id, replay[1])
                if existing is not None:
                    return existing, AgentKind.NATIVE, False
            agent = await repo.get_agent(tenant_id, agent_id, lock=True)
            if agent is None:
                raise NotFound(AGENT_NOT_FOUND)
            if agent.kind is not AgentKind.NATIVE:
                raise Conflict("Only native agents receive versions from Studio.")
            role: Role = data.get("published_by_role") or "builder"
            actor = Actor(tenant_id, data["published_by"], role)
            decision = decide(
                agent, await repo.grants(tenant_id, agent_id), [], actor, AccessAction.PUBLISH
            )
            if decision.reason is Reason.AGENT_RETIRED:
                raise Conflict("Retired agents cannot publish new versions.")
            if not decision.allowed:
                raise Forbidden("The publishing user may not publish this agent.")
            body = data["snapshot"]
            capabilities = body.get("capabilities")
            snapshot = build_snapshot(
                instructions=body["instructions"],
                model=body.get("model"),
                tools=body.get("tools") or [],
                input_schema=body.get("input_schema"),
                pricing_ref=body.get("pricing_ref"),
                endpoint=None,
                capabilities=agent.capabilities if capabilities is None else capabilities,
                external_version=None,
            )
            version = await self._append_version(
                repo,
                agent,
                snapshot,
                ProvenanceSource.STUDIO,
                data["published_by"],
                source_ref=data.get("source_ref"),
            )
            await self._complete(repo, tenant_id, scope, key, agent.id, version.version)
        return version, AgentKind.NATIVE, True

    async def get_internal_version(
        self, tenant_id: UUID, agent_id: UUID, number: int
    ) -> tuple[Version, AgentKind]:
        async with self._uow() as repo:
            agent = await repo.get_agent(tenant_id, agent_id)
            version = await repo.get_version(tenant_id, agent_id, number) if agent else None
        if agent is None or version is None:
            raise NotFound("Version not found.")
        return version, agent.kind

    async def check_access(
        self,
        tenant_id: UUID,
        user_id: UUID,
        role: Role,
        action: AccessAction,
        agent_id: UUID,
        version: int | None,
    ) -> tuple[Decision, Agent | None]:
        actor = Actor(tenant_id, user_id, role)
        async with self._uow() as repo:
            agent = await repo.get_agent(tenant_id, agent_id)
            if agent is None:
                return Decision(Reason.NOT_FOUND), None
            grants = await repo.grants(tenant_id, agent_id)
            versions = (
                await repo.versions(tenant_id, agent_id) if action is AccessAction.LAUNCH else []
            )
        return decide(agent, grants, versions, actor, action, version), agent

    async def export_catalog(
        self, tenant_id: UUID | None, cursor: str | None, limit: int
    ) -> Page[AgentBundle]:
        scope = f"export:{tenant_id or '*'}"
        after = self._position(scope, cursor)
        async with self._uow() as repo:
            bundles = await repo.export_agents(tenant_id, after, limit + 1)
        page = bundles[:limit]
        next_cursor = None
        if len(bundles) > limit:
            last = page[-1].agent
            next_cursor = self._next(scope, last.created_at, last.id)
        return Page(page, next_cursor)
