import { useCallback } from "react";
import { useSearchParams } from "react-router";

/**
 * Filters, sorting and pagination cursors live in the URL so views are shareable and survive
 * reloads. Changing any filter resets the cursor.
 */
export function useSearchState<K extends string>(defaults: Record<K, string>) {
  const [params, setParams] = useSearchParams();
  const values = Object.fromEntries(
    (Object.keys(defaults) as K[]).map((key) => [key, params.get(key) ?? defaults[key]]),
  ) as Record<K, string>;

  const set = useCallback(
    (
      patch: Partial<Record<K | "cursor" | "trail", string | null>>,
      options: { keepCursor?: boolean } = {},
    ) => {
      setParams(
        (current) => {
          const next = new URLSearchParams(current);
          for (const [key, value] of Object.entries(patch) as [
            string,
            string | null | undefined,
          ][]) {
            const fallback = (defaults as Record<string, string>)[key];
            if (value === null || value === undefined || value === "" || value === fallback)
              next.delete(key);
            else next.set(key, value);
          }
          if (!options.keepCursor && !("cursor" in patch)) {
            next.delete("cursor");
            next.delete("trail");
          }
          return next;
        },
        { replace: true },
      );
    },
    [defaults, setParams],
  );

  return [values, set] as const;
}

/** Cursor pagination with a back trail kept in the URL (`cursor`, `trail`). */
export function useCursor() {
  const [params, setParams] = useSearchParams();
  const cursor = params.get("cursor");
  const trail = params.get("trail")?.split(",").filter(Boolean) ?? [];

  const next = (nextCursor: string) =>
    setParams((current) => {
      const p = new URLSearchParams(current);
      p.set("trail", [...trail, cursor ?? "~"].join(","));
      p.set("cursor", nextCursor);
      return p;
    });
  const previous = () =>
    setParams((current) => {
      const p = new URLSearchParams(current);
      const back = [...trail];
      const prev = back.pop();
      if (!prev || prev === "~") p.delete("cursor");
      else p.set("cursor", prev);
      if (back.length) p.set("trail", back.join(","));
      else p.delete("trail");
      return p;
    });

  return { cursor, hasPrevious: trail.length > 0, next, previous };
}
