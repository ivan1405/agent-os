import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { AppProviders, createQueryClient } from "@/app/providers";
import { appRoutes } from "@/app/router";
import { DEV_TENANTS, DEV_USERS } from "@/features/identity/devAccounts";
import { db } from "@/mocks/db";
import type { ThemeId } from "@/styles/themes";

export type DevEmail = (typeof DEV_USERS)[number]["email"];

/** Starts a mock session as a development account, as if they had signed in. */
export function signInAs(email: string, tenantSlug?: string): void {
  const user = DEV_USERS.find((u) => u.email === email);
  if (!user) throw new Error(`Unknown dev account ${email}`);
  const slug = tenantSlug ?? user.memberships[0]?.tenant;
  const tenant = DEV_TENANTS.find((t) => t.slug === slug);
  db.session = { userId: user.id, tenantId: tenant?.id ?? null };
}

/** Renders the whole application (shell, gating, routes) at `path` against the mock API. */
export function renderApp(path: string, { theme = "a" as ThemeId } = {}) {
  const router = createMemoryRouter(appRoutes(), { initialEntries: [path] });
  const client = createQueryClient();
  client.setDefaultOptions({ queries: { ...client.getDefaultOptions().queries, retry: false } });
  const user = userEvent.setup();
  const view = render(
    <AppProviders client={client} theme={theme}>
      <RouterProvider router={router} />
    </AppProviders>,
  );
  return { ...view, router, client, user };
}

/** Waits until the page heading is shown, i.e. the shell, capabilities and lazy route loaded. */
export async function findPage(name: string | RegExp) {
  return screen.findByRole("heading", { level: 1, name }, { timeout: 4000 });
}

export async function waitForIdle(client: ReturnType<typeof createQueryClient>) {
  await waitFor(() => expect(client.isFetching()).toBe(0), { timeout: 4000 });
}
