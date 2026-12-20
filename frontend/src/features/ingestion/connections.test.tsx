import { screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { expect, it, vi } from "vitest";
import { API } from "@/mocks/http";
import { server } from "@/mocks/node";
import { findPage, renderApp, signInAs } from "@/test/render";

const path = `${API}/ingestion/connections`;
const base = {
  organization: null,
  created_at: "2026-12-19T09:00:00Z",
  last_sync_at: null,
  failure: null,
  agents: [],
  sign_in: false,
  account: null,
  needs_scope: false,
};

function providers(signIn: "available" | "needs_setup") {
  return http.get(`${API}/ingestion/connection-providers`, () =>
    HttpResponse.json({
      items: [
        { kind: "github_copilot", sign_in: signIn },
        { kind: "openai", sign_in: "unsupported" },
        { kind: "anthropic", sign_in: "unsupported" },
        { kind: "copilot_studio", sign_in: signIn },
      ],
    }),
  );
}

it("connects OpenAI with just an API key and removes it without showing the key", async () => {
  const connection = {
    ...base,
    id: "90000000-0000-4000-8000-000000000001",
    name: "OpenAI",
    kind: "openai",
    last_sync_at: "2026-12-19T09:15:00Z",
    agents: [
      {
        external_id: "agent_1",
        name: "API helper",
        description: null,
        model: "gpt-5",
        updated_at: null,
      },
    ],
  };
  let items: (typeof connection)[] = [];
  let submitted: unknown;
  server.use(
    providers("needs_setup"),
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
  const dialog = screen.getByRole("dialog", { name: "Connect an account" });
  await user.selectOptions(within(dialog).getByLabelText("Provider"), "openai");
  expect(within(dialog).getByRole("link", { name: /Open OpenAI API keys/ })).toHaveAttribute(
    "href",
    "https://platform.openai.com/api-keys",
  );
  expect(within(dialog).queryByLabelText(/^Connection name/)).not.toBeInTheDocument();
  const token = within(dialog).getByLabelText(/^API key/);
  expect(token).toHaveAttribute("type", "password");
  await user.type(token, "test-credential");
  await user.click(within(dialog).getByRole("button", { name: "Connect" }));
  expect(await within(panel).findByText("OpenAI")).toBeInTheDocument();
  expect(within(panel).getByText("Synced · 1 agent")).toBeInTheDocument();
  expect(screen.queryByDisplayValue("test-credential")).not.toBeInTheDocument();
  expect(submitted).toEqual({
    name: "OpenAI",
    kind: "openai",
    organization: null,
    token: "test-credential",
  });
  await user.click(within(panel).getByRole("button", { name: "Remove OpenAI" }));
  await user.click(
    within(screen.getByRole("dialog", { name: "Remove connection" })).getByRole("button", {
      name: "Remove",
    }),
  );
  expect(await within(panel).findByText("No remote accounts connected.")).toBeInTheDocument();
});

it("explains admin setup when Microsoft sign-in is not configured and keeps the manual form", async () => {
  let submitted: unknown;
  server.use(
    providers("needs_setup"),
    http.get(path, () => HttpResponse.json({ items: [], next_cursor: null })),
    http.post(path, async ({ request }) => {
      submitted = await request.json();
      return HttpResponse.json(
        {
          ...base,
          id: "90000000-0000-4000-8000-000000000002",
          name: "Studio",
          kind: "copilot_studio",
        },
        { status: 201 },
      );
    }),
  );
  signInAs("ada@northwind.example");
  const { user } = renderApp("/ingestion");
  await findPage("Ingestion");
  await user.click(screen.getByRole("button", { name: "Add connection" }));
  const dialog = screen.getByRole("dialog", { name: "Connect an account" });
  const signIn = within(dialog).getByRole("button", { name: "Sign in with Microsoft" });
  expect(signIn).toBeDisabled();
  expect(
    await within(dialog).findByText(/needs a one-time setup by your Agent OS administrator/),
  ).toBeInTheDocument();
  expect(within(dialog).queryByLabelText(/^Entra tenant ID/)).not.toBeInTheDocument();
  await user.click(within(dialog).getByRole("button", { name: "Advanced" }));
  await user.clear(within(dialog).getByLabelText(/^Connection name/));
  await user.type(within(dialog).getByLabelText(/^Connection name/), "Studio");
  await user.type(
    within(dialog).getByLabelText(/^Dataverse environment URL/),
    "https://contoso.crm.dynamics.com",
  );
  await user.type(
    within(dialog).getByLabelText(/^Entra tenant ID/),
    "7e31ad65-b60a-4e29-9edc-87b2d865a843",
  );
  await user.type(
    within(dialog).getByLabelText(/^Entra application ID/),
    "87ddabcd-d96b-40bc-b251-7f325b32e159",
  );
  await user.type(within(dialog).getByLabelText(/^Provider credential/), "client-secret");
  await user.click(within(dialog).getByRole("button", { name: "Connect" }));
  await screen.findByText("Connection added. The first sync will start automatically.");
  expect(submitted).toEqual({
    kind: "copilot_studio",
    name: "Studio",
    organization: null,
    environment_url: "https://contoso.crm.dynamics.com",
    tenant_id: "7e31ad65-b60a-4e29-9edc-87b2d865a843",
    client_id: "87ddabcd-d96b-40bc-b251-7f325b32e159",
    token: "client-secret",
  });
});

it("redirects to Microsoft sign-in when it is configured", async () => {
  const assign = vi.fn();
  vi.stubGlobal("location", { ...window.location, assign });
  let started: unknown;
  server.use(
    providers("available"),
    http.get(path, () => HttpResponse.json({ items: [], next_cursor: null })),
    http.post(`${path}/sign-in`, async ({ request }) => {
      started = await request.json();
      return HttpResponse.json({
        authorization_url:
          "https://login.microsoftonline.com/organizations/oauth2/v2.0/authorize?x=1",
      });
    }),
  );
  try {
    signInAs("ada@northwind.example");
    const { user } = renderApp("/ingestion");
    await findPage("Ingestion");
    await user.click(screen.getByRole("button", { name: "Add connection" }));
    const dialog = screen.getByRole("dialog", { name: "Connect an account" });
    const signIn = within(dialog).getByRole("button", { name: "Sign in with Microsoft" });
    await vi.waitFor(() => expect(signIn).toBeEnabled());
    await user.click(signIn);
    await vi.waitFor(() =>
      expect(assign).toHaveBeenCalledWith(
        "https://login.microsoftonline.com/organizations/oauth2/v2.0/authorize?x=1",
      ),
    );
    expect(started).toEqual({ kind: "copilot_studio" });
  } finally {
    vi.unstubAllGlobals();
  }
});

it("finishes the provider callback, then saves the chosen environment", async () => {
  const id = "90000000-0000-4000-8000-000000000003";
  const pending = {
    ...base,
    id,
    name: "Copilot Studio (ada@contoso.com)",
    kind: "copilot_studio",
    sign_in: true,
    account: "ada@contoso.com",
    needs_scope: true,
  };
  let completed: unknown;
  let chosen: unknown;
  server.use(
    http.get(path, () => HttpResponse.json({ items: [], next_cursor: null })),
    http.post(`${path}/sign-in/complete`, async ({ request }) => {
      completed = await request.json();
      return HttpResponse.json(pending, { status: 201 });
    }),
    http.get(`${path}/${id}/scopes`, () =>
      HttpResponse.json({
        items: [
          {
            value: "https://contoso.crm4.dynamics.com",
            label: "Contoso",
            description: "https://contoso.crm4.dynamics.com",
          },
        ],
      }),
    ),
    http.put(`${path}/${id}/scope`, async ({ request }) => {
      chosen = await request.json();
      return HttpResponse.json({
        ...pending,
        name: "Copilot Studio (Contoso)",
        needs_scope: false,
      });
    }),
  );
  signInAs("ada@northwind.example");
  const { user, router } = renderApp(
    "/ingestion/connections/callback?code=one-time-code&state=signed-state",
  );
  expect(
    await screen.findByRole("heading", { name: "Choose a Copilot Studio environment" }),
  ).toBeInTheDocument();
  expect(router.state.location.search).toBe("");
  expect(completed).toEqual({ code: "one-time-code", state: "signed-state" });
  await user.click(await screen.findByRole("radio", { name: /Contoso/ }));
  await user.click(screen.getByRole("button", { name: "Start syncing" }));
  await findPage("Ingestion");
  expect(chosen).toEqual({ value: "https://contoso.crm4.dynamics.com", repository: null });
});

it("reports a cancelled provider sign-in", async () => {
  signInAs("ada@northwind.example");
  renderApp("/ingestion/connections/callback?error=access_denied&state=x");
  expect(
    await screen.findByText("Sign-in was cancelled or access was not approved."),
  ).toBeInTheDocument();
});
