import { act, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { DEV_TENANTS } from "@/features/identity/devAccounts";
import { http, HttpResponse } from "msw";
import { db } from "@/mocks/db";
import { server } from "@/mocks/node";
import { findPage, renderApp, signInAs } from "@/test/render";

const [northwind, contoso] = DEV_TENANTS;

describe("sign-in", () => {
  it("sends signed-out visitors to sign-in and back to where they were going", async () => {
    const { user, router } = renderApp("/usage");
    await screen.findByRole("heading", { level: 1, name: "Sign in" }, { timeout: 4000 });
    await user.type(screen.getByLabelText("Email"), "ada@northwind.example");
    await user.type(screen.getByLabelText("Password"), "agentos-dev");
    await user.click(screen.getByRole("button", { name: /sign in/i }));
    await findPage("Usage & cost");
    expect(router.state.location.pathname).toBe("/usage");
  });

  it("explains a wrong password", async () => {
    const { user } = renderApp("/registry");
    await screen.findByRole("heading", { level: 1, name: "Sign in" }, { timeout: 4000 });
    await user.type(screen.getByLabelText("Email"), "ada@northwind.example");
    await user.type(screen.getByLabelText("Password"), "wrong");
    await user.click(screen.getByRole("button", { name: /sign in/i }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });
});

describe("capability gating", () => {
  it("shows an unlicensed module as locked in the navigation and on its page", async () => {
    signInAs("maya@contoso.example");
    renderApp("/usage");
    expect(await screen.findByText(/is not licensed/)).toBeInTheDocument();
    const nav = screen.getByRole("navigation", { name: "Main" });
    expect(within(nav).getAllByText("(Not licensed)").length).toBeGreaterThan(0);
  });

  it("keeps the shell usable when an optional module is not deployed", async () => {
    db.unavailable.add("evaluations");
    signInAs("ada@northwind.example");
    renderApp("/evaluations");
    expect(await screen.findByText("Evaluations is unavailable")).toBeInTheDocument();
    const nav = screen.getByRole("navigation", { name: "Main" });
    expect(within(nav).getByRole("link", { name: /Registry/ })).toBeInTheDocument();
    expect(within(nav).queryByRole("link", { name: /Evaluations/ })).not.toBeInTheDocument();
  });

  it("denies pages the role cannot use", async () => {
    signInAs("alan@northwind.example");
    renderApp("/admin/members");
    expect(await screen.findByText("You don't have access")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Identity" })).toBeInTheDocument();
  });

  it("hides actions the role cannot perform", async () => {
    signInAs("alan@northwind.example");
    renderApp("/registry");
    await findPage("Registry");
    await screen.findByRole("region", { name: "Agents" });
    expect(screen.queryByRole("link", { name: /register agent/i })).not.toBeInTheDocument();
  });
});

describe("tenant switching", () => {
  it("drops every cached query of the previous tenant", async () => {
    signInAs("linus@both.example", "northwind");
    const { user, client } = renderApp("/registry");
    await findPage("Registry");
    await screen.findByRole("region", { name: "Agents" });
    const tenantOf = () =>
      client
        .getQueryCache()
        .getAll()
        .map((q) => q.queryKey[0]);
    expect(tenantOf()).toContain(northwind.id);

    await user.click(screen.getByRole("button", { name: /switch organization/i }));
    await user.click(await screen.findByRole("menuitem", { name: /Contoso Retail/ }));

    await waitFor(() => expect(db.session?.tenantId).toBe(contoso.id));
    await waitFor(() => expect(tenantOf()).not.toContain(northwind.id));
    expect(
      await screen.findByRole("button", { name: /Organization: Contoso Retail/ }),
    ).toBeInTheDocument();
  });
});

describe("sign-out", () => {
  it("keeps the user signed in when the sign-out request fails", async () => {
    signInAs("ada@northwind.example");
    const { user } = renderApp("/registry");
    await findPage("Registry");
    server.use(http.post("/api/v1/auth/logout", () => HttpResponse.error()));
    await user.click(screen.getByRole("button", { name: /^Account:/ }));
    await user.click(await screen.findByRole("menuitem", { name: /Sign out/ }));
    expect(await screen.findByText(/still signed in/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Registry" })).toBeInTheDocument();
  });
});

describe("offline", () => {
  const original = Object.getOwnPropertyDescriptor(window.navigator, "onLine");
  afterEach(() => {
    if (original) Object.defineProperty(window.navigator, "onLine", original);
    else Reflect.deleteProperty(window.navigator, "onLine");
  });

  it("tells the user that changes are disabled", async () => {
    signInAs("ada@northwind.example");
    renderApp("/registry");
    await findPage("Registry");
    Object.defineProperty(window.navigator, "onLine", { configurable: true, get: () => false });
    act(() => {
      window.dispatchEvent(new Event("offline"));
    });
    expect(await screen.findByText(/You are offline/)).toBeInTheDocument();
  });
});
