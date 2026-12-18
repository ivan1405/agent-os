import type { ReactNode } from "react";
import { Button } from "./Button";
import { PanelFooter } from "./Panel";

export function Pagination({
  summary,
  hasPrevious,
  nextCursor,
  onPrevious,
  onNext,
}: {
  summary: ReactNode;
  hasPrevious: boolean;
  nextCursor: string | null;
  onPrevious: () => void;
  onNext: (cursor: string) => void;
}) {
  return (
    <PanelFooter>
      <span>{summary}</span>
      <nav aria-label="Pagination" className="ml-auto flex gap-1.5">
        <Button size="sm" disabled={!hasPrevious} onClick={onPrevious}>
          Previous
        </Button>
        <Button size="sm" disabled={!nextCursor} onClick={() => nextCursor && onNext(nextCursor)}>
          Next
        </Button>
      </nav>
    </PanelFooter>
  );
}
