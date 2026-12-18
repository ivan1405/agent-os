/** Display names for module ids in the catalog (contracts/modules). */
export const MODULE_NAMES: Record<string, string> = {
  "api-gateway": "API gateway",
  identity: "Identity",
  licensing: "Licensing",
  registry: "Registry",
  marketplace: "Marketplace",
  studio: "Studio",
  runtime: "Runtime",
  "model-gateway": "Model gateway",
  distribution: "Distribution",
  ingestion: "Ingestion",
  observability: "Observability",
  finops: "FinOps",
  evaluations: "Evaluations",
  governance: "Governance",
};

export function moduleName(id: string): string {
  return MODULE_NAMES[id] ?? id;
}
