import type { UsageSource } from "@/features/finops/api";
import type { SourceKind, ToolKind } from "@/features/ingestion/api";

export type ProviderKey = "anthropic" | "openai" | "microsoft" | "google" | "generic";

export const PROVIDER_LABEL: Record<ProviderKey, string> = {
  anthropic: "Anthropic",
  openai: "OpenAI",
  microsoft: "Microsoft",
  google: "Google",
  generic: "Unknown provider",
};

const TOOL_PROVIDERS: Record<ToolKind, ProviderKey> = {
  claude_code: "anthropic",
  codex: "openai",
  copilot: "microsoft",
};

export function providerForTool(tool: ToolKind): ProviderKey {
  return TOOL_PROVIDERS[tool];
}

export function providerForSource(source: UsageSource | SourceKind): ProviderKey {
  switch (source) {
    case "claude_code":
    case "codex":
    case "copilot":
      return providerForTool(source);
    default:
      return "generic";
  }
}

export function providerForRegistry(provider: string | null | undefined): ProviderKey {
  switch (provider?.trim().toLowerCase()) {
    case "anthropic":
    case "claude":
    case "claude code":
      return "anthropic";
    case "openai":
    case "open ai":
    case "codex":
      return "openai";
    case "microsoft":
    case "github":
    case "github copilot":
    case "copilot":
    case "copilot cli":
      return "microsoft";
    case "google":
    case "gemini":
      return "google";
    default:
      return "generic";
  }
}

export function providerForModel(model: string | null | undefined): ProviderKey {
  const name = model?.trim().toLowerCase();
  if (name?.startsWith("claude-")) return "anthropic";
  if (name?.startsWith("gpt-")) return "openai";
  if (name?.startsWith("gemini-")) return "google";
  if (name?.startsWith("copilot-")) return "microsoft";
  return "generic";
}
