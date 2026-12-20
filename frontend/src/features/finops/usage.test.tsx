import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { server } from "@/mocks/node";
import { findPage, renderApp, signInAs } from "@/test/render";

describe("Usage & cost", () => {
  it("shows cost with units, freshness and simulated labels", async () => {
    signInAs("ada@northwind.example");
    renderApp("/usage");
    await findPage("Usage & cost");
    expect(await screen.findByText("Estimated cost")).toBeInTheDocument();
    expect(await screen.findAllByText(/UTC/)).not.toHaveLength(0);
    expect(screen.getAllByText(/Simulated|sim\./).length).toBeGreaterThan(0);
  });

  it("keeps filters in the URL", async () => {
    signInAs("ada@northwind.example");
    const { router } = renderApp("/usage?group=model");
    await findPage("Usage & cost");
    expect(router.state.location.search).toContain("group=model");
  });

  it("shows icons on the source filter and source cost breakdown", async () => {
    signInAs("ada@northwind.example");
    const { user } = renderApp("/usage?group=source");
    await findPage("Usage & cost");
    const source = screen.getByRole("combobox", { name: /^Source/ });
    await user.selectOptions(source, "claude_code");
    expect(source).toHaveDisplayValue("Claude Code");
    expect(source.parentElement?.querySelector("img")).toHaveAttribute(
      "src",
      expect.stringContaining("claude-mark"),
    );
    const table = await screen.findByRole("region", { name: "Cost by Source" });
    const claude = await within(table).findByRole("button", { name: "Claude Code" });
    expect(claude.querySelector("img")).toHaveAttribute("alt", "");
  });

  it("narrows every cost query to my own imported activity", async () => {
    const owners: (string | null)[] = [];
    server.events.on("request:start", ({ request }) => {
      const url = new URL(request.url);
      if (url.pathname.startsWith("/api/v1/finops/"))
        owners.push(url.searchParams.get("imported_by"));
    });
    signInAs("ada@northwind.example");
    const { router, user } = renderApp("/usage");
    await findPage("Usage & cost");
    await screen.findByText("Estimated cost");
    expect(owners).not.toContain("me");
    owners.length = 0;
    await user.click(screen.getByRole("checkbox", { name: "Only my activity" }));
    expect(router.state.location.search).toContain("mine=1");
    await waitFor(() => expect(owners.filter((o) => o === "me").length).toBeGreaterThanOrEqual(3));
    expect(await screen.findAllByText("Not shown for only my activity")).not.toHaveLength(0);
    server.events.removeAllListeners();
  });
});
