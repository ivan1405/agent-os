import { useEffect, useState, type FormEvent } from "react";
import { Navigate, useNavigate, useSearchParams } from "react-router";
import mark from "@/assets/parser-mark.svg";
import { Button } from "@/components/ui/Button";
import { Field, TextInput } from "@/components/ui/Form";
import { InlineNotice } from "@/components/ui/States";
import { ApiError } from "@/lib/api/client";
import { useSession } from "@/lib/auth/session";
import { DEV_PASSWORD, DEV_TENANTS, DEV_USERS } from "../devAccounts";

function safeNext(value: string | null): string {
  return value && value.startsWith("/") && !value.startsWith("//") ? value : "/";
}

function message(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === "network_error")
      return "Can't reach Agent OS. Check your connection and try again.";
    if (error.status === 401 || error.code === "unauthenticated")
      return "That email and password don't match an account.";
    if (error.status === 429) return "Too many attempts. Wait a minute, then try again.";
    if (error.status >= 500) return "Sign-in is unavailable right now. Try again in a moment.";
    return error.message;
  }
  return "Something went wrong. Try again.";
}

export function SignInPage() {
  const { status, signIn } = useSession();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const next = safeNext(params.get("next"));
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    document.title = "Sign in · Agent OS";
  }, []);

  if (status === "authenticated") return <Navigate to={next} replace />;

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!email.trim() || !password) {
      setError("Enter your email and password.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await signIn({ email: email.trim(), password });
      navigate(next, { replace: true });
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="grid min-h-dvh place-items-center bg-bg px-4 py-10">
      <div className="flex w-full max-w-[400px] flex-col gap-5">
        <div className="flex items-center gap-3">
          <span className="grid size-10 place-items-center rounded-md bg-brand">
            <img src={mark} alt="" className="size-6" />
          </span>
          <div>
            <p className="text-lg font-semibold">Agent OS</p>
            <p className="text-sm text-fg-2">Govern, build and run your organization's agents.</p>
          </div>
        </div>
        <section
          aria-labelledby="sign-in-title"
          className="rounded-lg border border-line bg-surface p-6 shadow-pop"
        >
          <h1 id="sign-in-title" className="text-xl font-semibold">
            Sign in
          </h1>
          <form className="mt-4 flex flex-col gap-4" onSubmit={submit} noValidate>
            {error ? <InlineNotice tone="bad">{error}</InlineNotice> : null}
            <Field label="Email">
              {(props) => (
                <TextInput
                  {...props}
                  type="email"
                  autoComplete="username"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                />
              )}
            </Field>
            <Field label="Password">
              {(props) => (
                <TextInput
                  {...props}
                  type="password"
                  autoComplete="current-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                />
              )}
            </Field>
            <Button type="submit" variant="primary" loading={busy} className="w-full">
              Sign in
            </Button>
          </form>
        </section>
        {import.meta.env.DEV ? (
          <DevAccounts
            onPick={(value) => {
              setEmail(value);
              setPassword(DEV_PASSWORD);
              setError(null);
            }}
          />
        ) : null}
      </div>
    </main>
  );
}

/** Development only: the synthetic accounts from contracts/auth/dev-accounts.json. */
function DevAccounts({ onPick }: { onPick: (email: string) => void }) {
  const tenantName = (slug: string) => DEV_TENANTS.find((t) => t.slug === slug)?.name ?? slug;
  return (
    <section
      aria-labelledby="dev-accounts"
      className="rounded-lg border border-dashed border-line bg-surface-2 p-4"
    >
      <h2 id="dev-accounts" className="text-sm font-semibold">
        Development accounts
      </h2>
      <p className="mt-0.5 text-xs text-muted">
        Synthetic users. Password: {DEV_PASSWORD}. Not available in production builds.
      </p>
      <ul className="mt-3 flex flex-col gap-1">
        {DEV_USERS.map((user) => (
          <li key={user.id}>
            <button
              type="button"
              onClick={() => onPick(user.email)}
              className="flex w-full items-center justify-between gap-3 rounded-md px-2 py-1.5 text-left text-sm hover:bg-surface"
            >
              <span className="font-medium">{user.name}</span>
              <span className="truncate text-xs text-fg-2">
                {user.platform_operator
                  ? "Platform operator"
                  : user.memberships.map((m) => `${tenantName(m.tenant)} · ${m.role}`).join(", ")}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
