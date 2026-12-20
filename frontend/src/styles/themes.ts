export type ThemeId = "a" | "b" | "c";

export interface ThemeDefinition {
  id: ThemeId;
  name: string;
  description: string;
  /** How discovery lists (Registry, Marketplace) open before the user picks a view. */
  discoveryView: "table" | "cards";
}

/** Product default. The lead picks the final direction by changing this one line. */
export const DEFAULT_THEME: ThemeId = "a";

export const THEMES: readonly ThemeDefinition[] = [
  {
    id: "a",
    name: "Parser navy",
    description: "Light surfaces, navy sidebar, Parser red accent.",
    discoveryView: "table",
  },
  {
    id: "b",
    name: "Operator dark",
    description: "Dense dark console, blue accent, monospace numbers.",
    discoveryView: "table",
  },
  {
    id: "c",
    name: "Quiet organization",
    description: "Neutral light surfaces, card-first discovery, teal accent.",
    discoveryView: "cards",
  },
];

export function isThemeId(value: unknown): value is ThemeId {
  return value === "a" || value === "b" || value === "c";
}

export function themeById(id: ThemeId): ThemeDefinition {
  const found =
    THEMES.find((theme) => theme.id === id) ?? THEMES.find((theme) => theme.id === DEFAULT_THEME);
  if (!found) throw new Error(`Unknown theme ${id}`);
  return found;
}
