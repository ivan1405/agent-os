import { screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { expect, it } from "vitest";
import { API } from "@/mocks/http";
import { server } from "@/mocks/node";
import { findPage, renderApp, signInAs } from "@/test/render";

it("connects and removes an OpenAI account without showing its credential", async () => {
  const path = `${API}/ingestion/connections`;
  const connection = {
    id: "90000000-0000-4000-8000-000000000001",
    name: "API activity",
    kind: "openai",
    organization: null,
    agent_id: null,
    created_at: "2026-12-19T09:00:00Z",
    last_sync_at: "2026-12-19T09:15:00Z",
    failure: null,
    report: {
      start_day: "2026-11-21",
      end_day: "2026-12-18",
      models: ["gpt-5"],
      input_tokens: 24,
      output_tokens: 12,
      requests: 4,
      active_users: null,
      usd_amount: "1.25",
    },
  };
  let items: (typeof connection)[] = [];
  let submitted: unknown;
  server.use(
    http.get(path, () => HttpResponse.json({ items, next_cursor: null })),
    http.post(path, async ({ request }) => {
      submitted = await request.json();
      items = [connection];
      return HttpResponse.json(connection, { status: 201 });
    }),
    http.delete(`${path}/${connection.id}`, () => {
      items = [];
      return new HttpResponse(null, { status: 204 });
    }),
  );
  signInAs("ada@northwind.example");
  const { user } = renderApp("/ingestion");
  await findPage("Ingestion");
  const panel = screen.getByRole("region", { name: "Connect account" });
  await user.click(within(panel).getByRole("button", { name: "Add connection" }));
  const dialog = screen.getByRole("dialog", { name: "Connect a provider account" });
  await user.selectOptions(within(dialog).getByLabelText("Provider"), "openai");
  expect(within(dialog).queryByLabelText(/^GitHub organization slug/)).not.toBeInTheDocument();
  await user.type(within(dialog).getByLabelText(/^Connection name/), "API activity");
  const token = within(dialog).getByLabelText(/^Provider credential/);
  expect(token).toHaveAttribute("type", "password");
  await user.type(token, "test-credential");
  await user.click(within(dialog).getByRole("button", { name: "Connect" }));
  expect(await within(panel).findByText("API activity")).toBeInTheDocument();
  expect(within(panel).getByText("$1.25 billed across OpenAI API products")).toBeInTheDocument();
  expect(screen.queryByDisplayValue("test-credential")).not.toBeInTheDocument();
  expect(submitted).toEqual({
    name: "API activity",
    kind: "openai",
    organization: null,
    token: "test-credential",
  });
  await user.click(within(panel).getByRole("button", { name: "Remove API activity" }));
  await user.click(
    within(screen.getByRole("dialog", { name: "Remove connection" })).getByRole("button", {
      name: "Remove",
    }),
  );
  expect(await within(panel).findByText("No remote accounts connected.")).toBeInTheDocument();
});
