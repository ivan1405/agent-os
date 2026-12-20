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

  it("drills from teams to the people in a team to what one person uses", async () => {
    signInAs("ada@northwind.example");
    const { router, user } = renderApp("/usage");
    await findPage("Usage & cost");
    const teams = await screen.findByRole("list", { name: "Teams" });
    expect(within(teams).getAllByText(/^Top spender: /).length).toBeGreaterThan(0);
    await user.click(within(teams).getByRole("button", { name: /^Engineering/ }));
    expect(router.state.location.search).toContain("team=Engineering");
    const people = await screen.findByRole("list", { name: "People in Engineering" });
    await user.click(await within(people).findByRole("button", { name: /^Grace Hopper/ }));
    expect(router.state.location.search).toMatch(/person=[0-9a-f-]{36}/);
    expect(await screen.findByRole("heading", { name: "Inside Grace Hopper" })).toBeInTheDocument();
    expect(await screen.findByRole("list", { name: "Models used by Grace Hopper" })).toBeVisible();
    const scope = screen.getByRole("navigation", { name: "Spend scope" });
    await user.click(within(scope).getByRole("button", { name: "Engineering" }));
    expect(router.state.location.search).not.toContain("person=");
    expect(await screen.findByRole("list", { name: "People in Engineering" })).toBeVisible();
  });

  it("keeps spend per person to admins", async () => {
    const people: string[] = [];
    server.events.on("request:start", ({ request }) => {
      const p = new URL(request.url).searchParams;
      if (p.get("dimension") === "person" || p.get("split") === "person" || p.get("person"))
        people.push(request.url);
    });
    signInAs("grace@northwind.example");
    renderApp("/usage?split=person&person=a1000000-0000-4000-8000-000000000001");
    await findPage("Usage & cost");
    expect(await screen.findByRole("list", { name: "Teams" })).toBeVisible();
    expect(screen.getByText("Spend per person is visible to workspace admins.")).toBeVisible();
    const split = screen.getByRole("radiogroup", { name: "Split spend by" });
    expect(within(split).queryByRole("radio", { name: "Person" })).not.toBeInTheDocument();
    expect(people).toEqual([]);
    server.events.removeAllListeners();
  });

  it("charts spend per week or month from one grouped series request", async () => {
    const series: URLSearchParams[] = [];
    server.events.on("request:start", ({ request }) => {
      const url = new URL(request.url);
      if (url.pathname === "/api/v1/finops/series") series.push(url.searchParams);
    });
    signInAs("ada@northwind.example");
    const { router, user } = renderApp("/usage?range=90d");
    await findPage("Usage & cost");
    expect(
      await screen.findByRole("heading", { name: "Spend over time by team" }),
    ).toBeInTheDocument();
    await waitFor(() => expect(series.at(-1)?.get("granularity")).toBe("week"));
    expect(series.at(-1)?.get("dimension")).toBe("team");
    await user.click(screen.getByRole("radio", { name: "Month" }));
    expect(router.state.location.search).toContain("every=month");
    await waitFor(() => expect(series.at(-1)?.get("granularity")).toBe("month"));
    expect(await screen.findByText(/UTC months/)).toBeInTheDocument();
    server.events.removeAllListeners();
  });
});
