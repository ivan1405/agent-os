// Keeps the mock layer honest against published contracts.
import { describe, expect, it } from "vitest";
import devAccounts from "../../../contracts/auth/dev-accounts.json";
import catalog from "../../../contracts/modules/catalog.json";
import { DEV_PASSWORD, DEV_TENANTS, DEV_USERS } from "@/features/identity/devAccounts";
import { ACTIONS } from "./capabilities";

describe("mock capabilities", () => {
  it.each(catalog.modules.map((m) => [m.id, m] as const))(
    "%s actions and minimum roles match contracts/modules/catalog.json",
    (id, module) => {
      const mock = (ACTIONS[id] ?? []).map(([action, role]) => `${action}:${role}`).sort();
      const published = module.actions.map((a) => `${a.id}:${a.min_role}`).sort();
      expect(mock).toEqual(published);
    },
  );
});

describe("development accounts", () => {
  it("match contracts/auth/dev-accounts.json", () => {
    const normalize = (users: readonly Record<string, unknown>[]) =>
      users.map((u) => ({
        id: u.id,
        email: u.email,
        name: u.name,
        memberships: u.memberships,
        platform_operator: Boolean(u.platform_operator),
      }));
    expect(DEV_PASSWORD).toBe(devAccounts.password);
    expect(DEV_TENANTS).toEqual(devAccounts.tenants);
    expect(normalize(DEV_USERS as unknown as Record<string, unknown>[])).toEqual(
      normalize(devAccounts.users as Record<string, unknown>[]),
    );
  });
});
