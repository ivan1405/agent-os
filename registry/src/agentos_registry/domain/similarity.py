"""Text-only similarity for agents already visible to the caller."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from itertools import combinations
from uuid import UUID

from agentos_registry.domain.model import Agent, Lifecycle

_WORD = re.compile(r"[^\W_]+")
_STOP_WORDS = frozenset(
    "a an and are as at be by for from in is it of on or that the this to was with".split()
)


@dataclass(frozen=True, slots=True)
class SimilarAgent[T]:
    agent: T
    score: float
    reasons: list[str]


@dataclass(frozen=True, slots=True)
class DuplicateCluster[T]:
    id: UUID
    score: float
    reasons: list[str]
    agents: list[T]


def _words(text: str) -> list[str]:
    return [word for word in _WORD.findall(text.casefold()) if word not in _STOP_WORDS]


@dataclass(frozen=True, slots=True)
class _Profile:
    name: set[str]
    trigrams: set[str]
    description: set[str]
    capabilities: set[str]
    tags: set[str]

    @classmethod
    def from_text(
        cls, name: str, description: str, capabilities: Iterable[str], tags: Iterable[str]
    ) -> _Profile:
        name_words = _words(name)
        padded = f"  {' '.join(name_words)}  "
        trigrams = {padded[i : i + 3] for i in range(len(padded) - 2)} if name_words else set()
        return cls(
            set(name_words),
            trigrams,
            set(_words(description)),
            set(_words(" ".join(capabilities))),
            set(_words(" ".join(tags))),
        )

    @classmethod
    def from_agent(cls, agent: Agent) -> _Profile:
        return cls.from_text(agent.name, agent.description, agent.capabilities, agent.tags)


@dataclass(slots=True)
class _Evidence:
    name: bool = False
    description: bool = False
    capabilities: set[str] = field(default_factory=set)
    tags: set[str] = field(default_factory=set)

    def merge(self, other: _Evidence) -> None:
        self.name |= other.name
        self.description |= other.description
        self.capabilities.update(other.capabilities)
        self.tags.update(other.tags)

    def reasons(self) -> list[str]:
        result = []
        if self.name:
            result.append("Similar name")
        if self.description:
            result.append("Overlapping description")
        if self.capabilities:
            result.append("Shared capabilities: " + ", ".join(sorted(self.capabilities)[:3]))
        if self.tags:
            result.append("Shared tags: " + ", ".join(sorted(self.tags)[:3]))
        return result


def _overlap(left: set[str], right: set[str], shared: set[str]) -> float:
    size = len(left) + len(right) - len(shared)
    return len(shared) / size if size else 0.0


def _compare(left: _Profile, right: _Profile) -> tuple[float, _Evidence]:
    name = max(
        _overlap(left.name, right.name, left.name & right.name),
        _overlap(left.trigrams, right.trigrams, left.trigrams & right.trigrams),
    )
    description = left.description & right.description
    capabilities = left.capabilities & right.capabilities
    tags = left.tags & right.tags
    weighted = (
        (left.name and right.name, 0.55, name),
        (
            left.description and right.description,
            0.25,
            _overlap(left.description, right.description, description),
        ),
        (
            left.capabilities and right.capabilities,
            0.15,
            _overlap(left.capabilities, right.capabilities, capabilities),
        ),
        (left.tags and right.tags, 0.05, _overlap(left.tags, right.tags, tags)),
    )
    weight = sum(weight for present, weight, _ in weighted if present)
    score = sum(weight * value for present, weight, value in weighted if present)
    return (score / weight if weight else 0.0), _Evidence(
        name >= 0.25, bool(description), capabilities, tags
    )


def find_similar(
    name: str,
    description: str,
    capabilities: Iterable[str],
    tags: Iterable[str],
    candidates: Iterable[Agent],
    *,
    exclude_id: UUID | None = None,
    threshold: float = 0.25,
    limit: int = 5,
) -> list[SimilarAgent[Agent]]:
    query = _Profile.from_text(name, description, capabilities, tags)
    matches = []
    for agent in candidates:
        if agent.lifecycle is Lifecycle.RETIRED or agent.id == exclude_id:
            continue
        score, evidence = _compare(query, _Profile.from_agent(agent))
        if score > 0 and score >= threshold:
            matches.append(SimilarAgent(agent, score, evidence.reasons()))
    matches.sort(
        key=lambda match: (-match.score, -match.agent.updated_at.timestamp(), match.agent.id)
    )
    return matches[:limit]


def find_duplicate_clusters(
    agents: Iterable[Agent], *, threshold: float = 0.38, limit: int = 20
) -> list[DuplicateCluster[Agent]]:
    active = {agent.id: agent for agent in agents if agent.lifecycle is not Lifecycle.RETIRED}
    profiles = {agent_id: _Profile.from_agent(agent) for agent_id, agent in active.items()}
    parents = {agent_id: agent_id for agent_id in active}
    scores: dict[UUID, float] = {}
    evidence: dict[UUID, _Evidence] = {}

    def root(agent_id: UUID) -> UUID:
        while parents[agent_id] != agent_id:
            parents[agent_id] = parents[parents[agent_id]]
            agent_id = parents[agent_id]
        return agent_id

    for left, right in combinations(profiles, 2):
        score, signals = _compare(profiles[left], profiles[right])
        if score <= 0 or score < threshold:
            continue
        first, second = sorted((root(left), root(right)))
        if first != second:
            parents[second] = first
            signals.merge(evidence.pop(second, _Evidence()))
            score = max(score, scores.pop(second, 0.0))
        evidence.setdefault(first, _Evidence()).merge(signals)
        scores[first] = max(score, scores.get(first, 0.0))

    members: dict[UUID, list[Agent]] = {}
    for agent_id, agent in active.items():
        cluster_id = root(agent_id)
        if cluster_id in scores:
            members.setdefault(cluster_id, []).append(agent)
    clusters = [
        DuplicateCluster(
            cluster_id,
            round(scores[cluster_id], 2),
            evidence[cluster_id].reasons(),
            sorted(group, key=lambda agent: (-agent.updated_at.timestamp(), agent.id)),
        )
        for cluster_id, group in members.items()
    ]
    clusters.sort(key=lambda cluster: (-cluster.score, -len(cluster.agents), cluster.id))
    return clusters[:limit]
