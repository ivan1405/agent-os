import type { registry } from "@/lib/api/generated";
import type { Agent } from "./state";

type R = registry.components["schemas"];
type Metadata = Pick<Agent, "name" | "description" | "capabilities" | "tags">;
const STOP = new Set(
  "a an and are as at be by for from in is it of on or that the this to was with".split(" "),
);
const words = (text: string) =>
  (
    text
      .toLowerCase()
      .replaceAll("ß", "ss")
      .replaceAll("ς", "σ")
      .match(/[\p{L}\p{N}]+/gu) ?? []
  ).filter((word) => !STOP.has(word));

function profile({ name = "", description = "", capabilities = [], tags = [] }: Partial<Metadata>) {
  const nameWords = words(name);
  const chars = [...`  ${nameWords.join(" ")}  `];
  return {
    name: new Set(nameWords),
    trigrams: new Set(
      nameWords.length ? chars.slice(2).map((_, i) => chars.slice(i, i + 3).join("")) : [],
    ),
    description: new Set(words(description)),
    capabilities: new Set(words(capabilities.join(" "))),
    tags: new Set(words(tags.join(" "))),
  };
}

type Profile = ReturnType<typeof profile>;
type Evidence = {
  name: boolean;
  description: boolean;
  capabilities: Set<string>;
  tags: Set<string>;
};

const intersect = (a: Set<string>, b: Set<string>) => new Set([...a].filter((v) => b.has(v)));
const jaccard = (a: Set<string>, b: Set<string>, shared = intersect(a, b)) =>
  shared.size / (a.size + b.size - shared.size || 1);

function compare(a: Profile, b: Profile) {
  const name = Math.max(jaccard(a.name, b.name), jaccard(a.trigrams, b.trigrams));
  const description = intersect(a.description, b.description);
  const capabilities = intersect(a.capabilities, b.capabilities);
  const tags = intersect(a.tags, b.tags);
  const fields = [
    [a.name.size && b.name.size, 0.55, name],
    [
      a.description.size && b.description.size,
      0.25,
      jaccard(a.description, b.description, description),
    ],
    [
      a.capabilities.size && b.capabilities.size,
      0.15,
      jaccard(a.capabilities, b.capabilities, capabilities),
    ],
    [a.tags.size && b.tags.size, 0.05, jaccard(a.tags, b.tags, tags)],
  ] as const;
  let weight = 0;
  let weighted = 0;
  for (const [present, fieldWeight, value] of fields) {
    if (!present) continue;
    weight += fieldWeight;
    weighted += fieldWeight * value;
  }
  return {
    score: weight ? weighted / weight : 0,
    evidence: { name: name >= 0.25, description: description.size > 0, capabilities, tags },
  };
}

const summarize = (terms: Set<string>) => [...terms].sort().slice(0, 3).join(", ");
function reasons(evidence: Evidence) {
  const items: string[] = [];
  if (evidence.name) items.push("Similar name");
  if (evidence.description) items.push("Overlapping description");
  if (evidence.capabilities.size)
    items.push(`Shared capabilities: ${summarize(evidence.capabilities)}`);
  if (evidence.tags.size) items.push(`Shared tags: ${summarize(evidence.tags)}`);
  return items;
}

const byUpdated = (a: Agent, b: Agent) =>
  Date.parse(b.updated_at) - Date.parse(a.updated_at) || a.id.localeCompare(b.id);

export function similarAgents(
  query: Partial<R["SimilarAgentsQuery"]>,
  candidates: Agent[],
): R["SimilarAgentOut"][] {
  const input = profile(query);
  return candidates
    .filter((agent) => agent.lifecycle !== "retired" && agent.id !== query.exclude_agent_id)
    .map((agent) => {
      const { score, evidence } = compare(input, profile(agent));
      return { agent, score, reasons: reasons(evidence) };
    })
    .filter((item) => item.score >= 0.25)
    .sort((a, b) => b.score - a.score || byUpdated(a.agent, b.agent))
    .slice(0, query.limit ?? 5);
}

export function duplicateClusters(candidates: Agent[], limit: number): R["DuplicateClusterOut"][] {
  const active = candidates.filter((agent) => agent.lifecycle !== "retired");
  const profiles = active.map(profile);
  const parents = new Map(active.map(({ id }) => [id, id]));
  const edges: { id: string; score: number; evidence: Evidence }[] = [];
  function root(id: string) {
    while (parents.get(id) !== id) {
      const parent = parents.get(id)!;
      parents.set(id, parents.get(parent)!);
      id = parents.get(id)!;
    }
    return id;
  }
  for (const [i, left] of active.entries()) {
    for (let j = i + 1; j < active.length; j++) {
      const { score, evidence } = compare(profiles[i]!, profiles[j]!);
      if (score < 0.38) continue;
      const [first, second] = [root(left.id), root(active[j]!.id)].sort() as [string, string];
      parents.set(second, first);
      edges.push({ id: first, score, evidence });
    }
  }
  const groups = new Map<string, { score: number; evidence: Evidence; agents: Agent[] }>();
  for (const edge of edges) {
    const id = root(edge.id);
    const group = groups.get(id);
    if (!group) {
      groups.set(id, { score: edge.score, evidence: edge.evidence, agents: [] });
      continue;
    }
    group.score = Math.max(group.score, edge.score);
    group.evidence.name ||= edge.evidence.name;
    group.evidence.description ||= edge.evidence.description;
    for (const term of edge.evidence.capabilities) group.evidence.capabilities.add(term);
    for (const term of edge.evidence.tags) group.evidence.tags.add(term);
  }
  for (const agent of active) groups.get(root(agent.id))?.agents.push(agent);
  return [...groups]
    .map(([id, group]) => ({
      id,
      score: Math.round(group.score * 100) / 100,
      reasons: reasons(group.evidence),
      agents: group.agents.sort(byUpdated),
    }))
    .sort(
      (a, b) => b.score - a.score || b.agents.length - a.agents.length || a.id.localeCompare(b.id),
    )
    .slice(0, limit);
}
