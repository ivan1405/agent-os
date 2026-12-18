import { Check, Copy } from "lucide-react";
import { useState } from "react";
import { cn } from "./cn";

export function CopyButton({ text, label = "Copy" }: { text: string; label?: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      onClick={() => {
        void navigator.clipboard?.writeText(text).then(() => {
          setCopied(true);
          window.setTimeout(() => setCopied(false), 1500);
        });
      }}
      className="inline-flex h-7 items-center gap-1 rounded-sm border border-line bg-surface px-2 text-xs text-fg-2 hover:text-fg"
    >
      {copied ? (
        <Check aria-hidden="true" className="size-3.5" />
      ) : (
        <Copy aria-hidden="true" className="size-3.5" />
      )}
      {copied ? "Copied" : label}
    </button>
  );
}

export function CodeBlock({
  children,
  label,
  copy,
  className,
}: {
  children: string;
  label: string;
  copy?: boolean;
  className?: string;
}) {
  return (
    <div className="relative min-w-0">
      <pre
        role="region"
        aria-label={label}
        tabIndex={0}
        className={cn(
          "code overflow-auto rounded-md border border-line bg-surface-2 px-3 py-2.5 text-xs leading-relaxed whitespace-pre text-fg-2",
          className,
        )}
      >
        {children}
      </pre>
      {copy ? (
        <div className="absolute top-1.5 right-1.5">
          <CopyButton text={children} />
        </div>
      ) : null}
    </div>
  );
}
