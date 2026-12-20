import type { RouteObject } from "react-router";

/** Sidebar groups. "Discover" and "Admin" follow the prototype; see Contract requests in the PR. */
export type NavGroup = "Workspace" | "Discover" | "Build" | "Operate" | "Govern" | "Admin";

export const NAV_GROUPS: readonly NavGroup[] = [
  "Workspace",
  "Discover",
  "Build",
  "Operate",
  "Govern",
  "Admin",
];

export interface NavEntry {
  label: string;
  group: NavGroup;
  /** Icon name resolved by the shell (app/shell/icons.ts). */
  icon: string;
  path: string;
  /** Hide the entry unless the principal holds this action (for example admin-only pages). */
  requires?: string;
}

/**
 * What a feature contributes to the shell (docs/architecture/frontend-features.md). A feature may
 * add more than one sidebar entry (FinOps has Usage & cost and Budgets & rates).
 */
export interface FeatureModule {
  /** Module id from module.yaml. */
  id: string;
  nav?: NavEntry | readonly NavEntry[];
  /** Routes mounted under the shell's router; the shell gates them on the module's capability. */
  routes: RouteObject[];
  /** Actions the feature needs; used to gate buttons, not to enforce access. */
  actions: string[];
}

export function navEntries(feature: FeatureModule): readonly NavEntry[] {
  if (!feature.nav) return [];
  return Array.isArray(feature.nav) ? feature.nav : [feature.nav as NavEntry];
}

/** Route handle read by the breadcrumbs. */
export interface CrumbHandle {
  crumb?: string;
  group?: NavGroup;
}

export function lazyPage<T extends Record<string, unknown>>(load: () => Promise<T>, name: keyof T) {
  return async () => {
    const module = await load();
    return { Component: module[name] as React.ComponentType };
  };
}
