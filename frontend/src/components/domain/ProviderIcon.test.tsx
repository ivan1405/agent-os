import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import {
  providerForAgent,
  providerForModel,
  providerForRegistry,
  providerForSource,
  providerForTool,
} from "@/lib/providers";
import { ProviderIcon } from "./ProviderIcon";

describe("ProviderIcon", () => {
  it("renders the supplied Claude mark with an accessible label", () => {
    render(<ProviderIcon provider={providerForTool("claude_code")} />);
    expect(screen.getByRole("img", { name: "Anthropic" })).toHaveAttribute(
      "src",
      expect.stringContaining("claude-mark.svg"),
    );
  });

  it.each([
    ["codex", "OpenAI", "openai-mark.webp"],
    ["copilot", "Microsoft", "copilot-mark.webp"],
  ] as const)("renders the supplied mark for %s", (tool, label, asset) => {
    render(<ProviderIcon provider={providerForTool(tool)} />);
    expect(screen.getByRole("img", { name: label })).toHaveAttribute(
      "src",
      expect.stringContaining(asset),
    );
  });

  it("uses the generic glyph for Gemini", () => {
    render(<ProviderIcon provider={providerForModel("gemini-2.5-pro")} />);
    expect(screen.getByRole("img", { name: "Google" })).toHaveAttribute("viewBox", "0 0 24 24");
  });

  it("uses a generic mark for an unknown provider and can hide a redundant icon", () => {
    const { rerender } = render(<ProviderIcon provider={providerForRegistry("Self-hosted")} />);
    expect(screen.getByRole("img", { name: "Unknown provider" })).toBeInTheDocument();
    rerender(<ProviderIcon provider={providerForSource("copilot")} decorative />);
    expect(screen.queryByRole("img")).not.toBeInTheDocument();
  });
});

describe("provider mapping", () => {
  it("maps usage sources and registry providers", () => {
    expect(providerForSource("codex")).toBe("openai");
    expect(providerForSource("native")).toBe("parser");
    expect(providerForRegistry(" GitHub ")).toBe("microsoft");
    expect(providerForRegistry("OpenAI")).toBe("openai");
  });

  it("uses Parser for native agents even when their model provider is set", () => {
    expect(providerForAgent("native", null)).toBe("parser");
    expect(providerForAgent("native", "OpenAI")).toBe("parser");
    expect(providerForAgent("external", "OpenAI")).toBe("openai");
    expect(providerForAgent("external", null)).toBeNull();
  });

  it.each([
    ["claude-sonnet-4", "anthropic"],
    ["GPT-4o", "openai"],
    ["gemini-2.5-pro", "google"],
    ["copilot-chat", "microsoft"],
    ["local-model", "generic"],
  ])("maps model %s to %s", (model, provider) => {
    expect(providerForModel(model)).toBe(provider);
  });
});
