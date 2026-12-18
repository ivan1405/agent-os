import type { Blocker } from "react-router";
import { ConfirmDialog } from "./Dialog";

export function UnsavedChangesDialog({ blocker }: { blocker: Blocker }) {
  return (
    <ConfirmDialog
      open={blocker.state === "blocked"}
      onOpenChange={(open) => {
        if (!open) blocker.reset?.();
      }}
      title="Discard unsaved changes?"
      description="You have edits that are not saved. Leaving this page discards them."
      confirmLabel="Discard and leave"
      danger
      onConfirm={() => blocker.proceed?.()}
    />
  );
}
