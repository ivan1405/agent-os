import { useCapabilitiesQuery } from "@/lib/capabilities/CapabilitiesProvider";
import { canPerform, moduleState } from "@/lib/capabilities/state";
import type { ModuleState } from "@/lib/capabilities/types";
import {
  NAV_GROUPS,
  navEntries,
  type FeatureModule,
  type NavEntry,
  type NavGroup,
} from "../featureModule";

export interface NavItem extends NavEntry {
  moduleId: string;
  state: ModuleState;
}

/**
 * Sidebar model from capabilities. Available modules link normally; unlicensed modules stay
 * visible with a lock so tenant members can discover them; unavailable, forbidden and unknown
 * modules are hidden (Modules & licenses lists them with the reason, and their routes explain why
 * if opened directly).
 */
export function useNavModel(modules: readonly FeatureModule[]) {
  const query = useCapabilitiesQuery();
  const groups: { group: NavGroup; items: NavItem[] }[] = [];
  if (query.data) {
    for (const group of NAV_GROUPS) {
      const items: NavItem[] = [];
      if (group === "Workspace" && query.data.tenant_id !== null)
        items.push({
          group,
          label: "Overview",
          icon: "overview",
          path: "/overview",
          moduleId: "workspace",
          state: "available",
        });
      for (const feature of modules) {
        const state = moduleState(query.data, feature.id);
        for (const entry of navEntries(feature)) {
          if (entry.group !== group) continue;
          if (state === "available" && entry.requires && !canPerform(query.data, entry.requires))
            continue;
          const discoverable = state === "unlicensed" && query.data.tenant_id !== null;
          if (state === "available" || discoverable)
            items.push({ ...entry, moduleId: feature.id, state });
        }
      }
      if (items.length) groups.push({ group, items });
    }
  }
  return { query, groups };
}
