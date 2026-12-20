import { Search } from "lucide-react";
import { useId, type ComponentProps, type ReactNode } from "react";
import { cn } from "./cn";

const control =
  "w-full rounded-md border border-line bg-surface px-2.5 text-sm text-fg placeholder:text-muted disabled:opacity-60 aria-invalid:border-bad-fg";

export function Field({
  label,
  hint,
  error,
  children,
  className,
  required,
}: {
  label: ReactNode;
  hint?: ReactNode;
  error?: string | null;
  required?: boolean;
  className?: string;
  children: (props: {
    id: string;
    "aria-describedby"?: string;
    "aria-invalid"?: boolean;
  }) => ReactNode;
}) {
  const id = useId();
  const hintId = `${id}-hint`;
  const errorId = `${id}-error`;
  const describedBy =
    [hint ? hintId : null, error ? errorId : null].filter(Boolean).join(" ") || undefined;
  return (
    <div className={cn("flex flex-col gap-1.5", className)}>
      <label htmlFor={id} className="text-[12.5px] font-medium">
        {label}
        {required ? <span className="text-muted"> (required)</span> : null}
      </label>
      {children({ id, "aria-describedby": describedBy, "aria-invalid": error ? true : undefined })}
      {hint ? (
        <p id={hintId} className="text-xs text-muted">
          {hint}
        </p>
      ) : null}
      {error ? (
        <p id={errorId} className="text-xs text-bad-fg">
          {error}
        </p>
      ) : null}
    </div>
  );
}

export function TextInput({ className, ...rest }: ComponentProps<"input">) {
  return <input className={cn(control, "h-[34px]", className)} {...rest} />;
}

export function TextArea({ className, ...rest }: ComponentProps<"textarea">) {
  return (
    <textarea className={cn(control, "min-h-[132px] py-2.5 leading-[1.55]", className)} {...rest} />
  );
}

export function Select({ className, ...rest }: ComponentProps<"select">) {
  return <select className={cn(control, "h-[34px] pr-7", className)} {...rest} />;
}

export function Checkbox({ className, ...rest }: Omit<ComponentProps<"input">, "type">) {
  return (
    <input
      type="checkbox"
      className={cn("size-4 shrink-0 accent-(--accent)", className)}
      {...rest}
    />
  );
}

export function SearchInput({
  label,
  className,
  ...rest
}: Omit<ComponentProps<"input">, "type"> & { label: string }) {
  return (
    <div
      className={cn(
        "flex h-[34px] min-w-0 items-center gap-2 rounded-md border border-line bg-surface px-2.5 text-muted focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-focus",
        className,
      )}
    >
      <Search aria-hidden="true" className="size-[15px] shrink-0" />
      <input
        type="search"
        aria-label={label}
        className="h-full min-w-0 flex-1 bg-transparent text-sm text-fg outline-none placeholder:text-muted"
        {...rest}
      />
    </div>
  );
}

export interface FilterOption {
  value: string;
  label: string;
}

/** Compact labelled filter ("Team: All") backed by a native select for keyboard and screen readers. */
export function FilterSelect({
  label,
  value,
  options,
  onChange,
  icon,
  allLabel = "All",
  defaultValue = "",
}: {
  label: string;
  value: string;
  options: FilterOption[];
  onChange: (value: string) => void;
  icon?: ReactNode;
  /** Label of the empty "no filter" option; null when a value is always required. */
  allLabel?: string | null;
  /** The unfiltered value; the control is highlighted when the value differs from it. */
  defaultValue?: string;
}) {
  const id = useId();
  const active = value !== defaultValue;
  return (
    <div
      className={cn(
        "relative inline-flex h-[34px] items-center gap-1.5 rounded-md border pl-2.5 text-sm whitespace-nowrap text-fg-2 focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-focus",
        active ? "border-accent bg-accent-soft text-fg" : "border-line bg-surface",
      )}
    >
      {icon}
      <label htmlFor={id}>{label}:</label>
      <select
        id={id}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="h-full appearance-none bg-transparent pr-7 font-medium text-fg outline-none"
      >
        {allLabel !== null ? <option value="">{allLabel}</option> : null}
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
      <svg
        aria-hidden="true"
        viewBox="0 0 16 16"
        className="pointer-events-none absolute right-2 size-3.5 text-muted"
      >
        <path d="M4 6l4 4 4-4" fill="none" stroke="currentColor" strokeWidth="1.6" />
      </svg>
    </div>
  );
}
