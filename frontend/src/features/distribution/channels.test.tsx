import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { findPage, renderApp, signInAs } from "@/test/render";

describe("Channels", () => {
  it("creates an MCP channel for an exact version and verifies it locally", async () => {
    signInAs("ada@northwind.example");
    const { user } = renderApp("/channels");
    await findPage("Channels");
    expect(
      await screen.findByRole("region", { name: "MCP client configuration" }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "New channel" }));
    const dialog = await screen.findByRole("dialog");
    const agent = within(dialog).getByLabelText(/^Agent/);
    await waitFor(() => expect(within(agent).getAllByRole("option").length).toBeGreaterThan(1));
    await user.selectOptions(agent, within(agent).getAllByRole("option")[1]!);
    await waitFor(() =>
      expect((within(dialog).getByLabelText(/^Version/) as HTMLSelectElement).value).toMatch(
        /^\d+$/,
      ),
    );
    await user.click(within(dialog).getByRole("button", { name: "Create channel" }));
    expect(
      await screen.findByRole("heading", { level: 1, name: / on MCP client$/ }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Run local test" }));
    expect(await screen.findByText("Local connection test passed.")).toBeInTheDocument();
  });
});
