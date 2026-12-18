import { useEffect, useState } from "react";

/**
 * A text box bound to a URL parameter: typing updates the box at once and the URL after a pause;
 * back/forward or "Clear filters" updates the box.
 */
export function useSearchText(committed: string, commit: (value: string) => void, delayMs = 250) {
  const [text, setText] = useState(committed);
  const [seen, setSeen] = useState(committed);
  if (committed !== seen) {
    setSeen(committed);
    setText(committed);
  }
  useEffect(() => {
    if (text === committed) return;
    const timer = window.setTimeout(() => commit(text), delayMs);
    return () => window.clearTimeout(timer);
  }, [text, committed, commit, delayMs]);
  return [text, setText] as const;
}
