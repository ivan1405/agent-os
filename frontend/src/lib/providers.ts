import type { ToolKind } from "@/features/ingestion/api";
import type { AgentKind } from "@/features/registry/api";

export type ProviderKey = "anthropic" | "openai" | "microsoft" | "google" | "parser" | "generic";

export const PROVIDER_LABEL: Record<ProviderKey, string> = {
  anthropic: "Anthropic",
  openai: "OpenAI",
  microsoft: "Microsoft",
  google: "Google",
  parser: "Parser",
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

export function providerForSource(source: string): ProviderKey {
  switch (source) {
    case "native":
      return "parser";
    case "claude_code":
    case "codex":
    case "copilot":
      return providerForTool(source);
    case "github_copilot":
    case "copilot_studio":
      return "microsoft";
    case "anthropic":
      return "anthropic";
    case "openai":
      return "openai";
    default:
      return "generic";
  }
}

export function providerForRegistry(provider: string | null | undefined): ProviderKey {
  switch (provider?.trim().toLowerCase()) {
    case "parser":
    case "agent os":
      return "parser";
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
    case "copilot studio":
      return "microsoft";
    case "google":
    case "gemini":
      return "google";
    default:
      return "generic";
  }
}

export function providerForAgent(kind: AgentKind, provider: string | null): ProviderKey | null {
  if (kind === "native") return "parser";
  return provider ? providerForRegistry(provider) : null;
}

export function providerForModel(model: string | null | undefined): ProviderKey {
  const name = model?.trim().toLowerCase();
  if (name?.startsWith("claude-")) return "anthropic";
  if (name?.startsWith("gpt-")) return "openai";
  if (name?.startsWith("gemini-")) return "google";
  if (name?.startsWith("copilot-")) return "microsoft";
  return "generic";
}
