import type { Capabilities, ModuleState } from "./types";

export function moduleState(capabilities: Capabilities | undefined, moduleId: string): ModuleState {
  const module = capabilities?.modules.find((m) => m.id === moduleId);
  if (!module) return "unknown";
  if (!module.available) return "unavailable";
  if (!module.licensed) return "unlicensed";
  if (module.actions.length === 0) return "forbidden";
  return "available";
}

export function canPerform(capabilities: Capabilities | undefined, action: string): boolean {
  const moduleId = action.split(".")[0];
  const module = capabilities?.modules.find((m) => m.id === moduleId);
  return Boolean(module?.available && module.licensed && module.actions.includes(action));
}

export const MODULE_STATE_LABEL: Record<ModuleState, string> = {
  unknown: "Not installed",
  unavailable: "Unavailable",
  unlicensed: "Not licensed",
  forbidden: "No access",
  available: "Available",
};
