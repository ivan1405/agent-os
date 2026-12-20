import claudeMark from "@/assets/claude-mark.svg";
import copilotMark from "@/assets/copilot-mark.webp";
import openaiMark from "@/assets/openai-mark.webp";
import parserMark from "@/assets/parser-mark.svg";
import { PROVIDER_LABEL, type ProviderKey } from "@/lib/providers";
import { cn } from "@/components/ui/cn";

const MARKS: Partial<Record<ProviderKey, string>> = {
  anthropic: claudeMark,
  microsoft: copilotMark,
  openai: openaiMark,
  parser: parserMark,
};

export function ProviderIcon({
  provider,
  className,
  decorative = false,
}: {
  provider: ProviderKey;
  className?: string;
  decorative?: boolean;
}) {
  const label = PROVIDER_LABEL[provider];
  const mark = MARKS[provider];
  if (mark)
    return (
      <img
        src={mark}
        alt={decorative ? "" : label}
        className={cn("object-contain", provider === "openai" && "dark:invert", className)}
        width="16"
        height="16"
      />
    );

  return (
    <svg
      className={className}
      width="16"
      height="16"
      viewBox="0 0 24 24"
      role={decorative ? undefined : "img"}
      aria-label={decorative ? undefined : label}
      aria-hidden={decorative || undefined}
    >
      {!decorative && <title>{label}</title>}
      <path
        d="m9 7-5 5 5 5m6-10 5 5-5 5"
        fill="none"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="2"
      />
    </svg>
  );
}
