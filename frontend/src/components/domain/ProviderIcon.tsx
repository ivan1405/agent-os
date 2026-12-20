import { PROVIDER_LABEL, type ProviderKey } from "@/lib/providers";

function ProviderMark({ provider }: { provider: ProviderKey }) {
  switch (provider) {
    case "anthropic":
      return (
        <path
          d="m12 2 .4 20M7 3.3l10 17.4M3.3 7l17.4 10M2 12l20 .4M3.3 17 20.7 7M7 20.7 17 3.3"
          fill="none"
          stroke="currentColor"
          strokeLinecap="round"
          strokeWidth="1.8"
        />
      );
    case "openai":
      return (
        <g fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round">
          {[0, 60, 120, 180, 240, 300].map((angle) => (
            <path
              key={angle}
              transform={`rotate(${angle} 12 12)`}
              d="m9.4 10.5 5.2-3v-3a4.5 4.5 0 0 0-7.8-.9L5 6.7"
            />
          ))}
        </g>
      );
    case "microsoft":
      return <path d="M2 2h9v9H2zm11 0h9v9h-9zM2 13h9v9H2zm11 0h9v9h-9z" />;
    case "google":
      return (
        <path d="M12 1a11 11 0 0 0 11 11 11 11 0 0 0-11 11A11 11 0 0 0 1 12 11 11 0 0 0 12 1Z" />
      );
    default:
      return (
        <path
          d="m9 7-5 5 5 5m6-10 5 5-5 5"
          fill="none"
          stroke="currentColor"
          strokeLinecap="round"
          strokeLinejoin="round"
          strokeWidth="2"
        />
      );
  }
}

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
  return (
    <svg
      className={className}
      width="16"
      height="16"
      viewBox="0 0 24 24"
      fill="currentColor"
      role={decorative ? undefined : "img"}
      aria-label={decorative ? undefined : label}
      aria-hidden={decorative || undefined}
    >
      {!decorative && <title>{label}</title>}
      <ProviderMark provider={provider} />
    </svg>
  );
}
