import type { Role } from "@/lib/auth/types";

/**
 * Synthetic development accounts from contracts/auth/dev-accounts.json (a test asserts they stay
 * in sync). Used by the sign-in helper in `vite` dev and by the mock API; never by production code.
 */
export interface DevUser {
  id: string;
  email: string;
  name: string;
  platform_operator?: boolean;
  memberships: { tenant: string; role: Role }[];
}

/** Synthetic local password shared by every development account. */
export const DEV_PASSWORD = "agentos-dev";

export const DEV_TENANTS = [
  { id: "0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01", slug: "northwind", name: "Northwind Labs" },
  { id: "6f2e8a91-3c4b-4d7e-8f10-2a9b5c6d7e02", slug: "contoso", name: "Contoso Retail" },
] as const;

export const DEV_USERS: DevUser[] = [
  {
    id: "a1000000-0000-4000-8000-000000000001",
    email: "ada@northwind.example",
    name: "Ada Lovelace",
    memberships: [{ tenant: "northwind", role: "admin" }],
  },
  {
    id: "a1000000-0000-4000-8000-000000000002",
    email: "grace@northwind.example",
    name: "Grace Hopper",
    memberships: [{ tenant: "northwind", role: "builder" }],
  },
  {
    id: "a1000000-0000-4000-8000-000000000003",
    email: "alan@northwind.example",
    name: "Alan Turing",
    memberships: [{ tenant: "northwind", role: "viewer" }],
  },
  {
    id: "b2000000-0000-4000-8000-000000000001",
    email: "maya@contoso.example",
    name: "Maya Patel",
    memberships: [{ tenant: "contoso", role: "admin" }],
  },
  {
    id: "b2000000-0000-4000-8000-000000000002",
    email: "omar@contoso.example",
    name: "Omar Haddad",
    memberships: [{ tenant: "contoso", role: "builder" }],
  },
  {
    id: "c3000000-0000-4000-8000-000000000001",
    email: "linus@both.example",
    name: "Linus Berg",
    memberships: [
      { tenant: "northwind", role: "builder" },
      { tenant: "contoso", role: "viewer" },
    ],
  },
  {
    id: "d4000000-0000-4000-8000-000000000001",
    email: "operator@agentos.example",
    name: "Platform Operator",
    platform_operator: true,
    memberships: [],
  },
];
