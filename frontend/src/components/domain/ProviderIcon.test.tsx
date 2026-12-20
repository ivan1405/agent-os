import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import {
  providerForModel,
  providerForRegistry,
  providerForSource,
  providerForTool,
} from "@/lib/providers";
import { ProviderIcon } from "./ProviderIcon";

describe("ProviderIcon", () => {
  it("renders a labelled monochrome mark", () => {
    render(<ProviderIcon provider={providerForTool("claude_code")} />);
    expect(screen.getByRole("img", { name: "Anthropic" })).toHaveAttribute("fill", "currentColor");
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
    expect(providerForSource("native")).toBe("generic");
    expect(providerForRegistry(" GitHub ")).toBe("microsoft");
    expect(providerForRegistry("OpenAI")).toBe("openai");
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
