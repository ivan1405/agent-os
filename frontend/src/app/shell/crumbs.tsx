import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

interface CrumbState {
  title: string | null;
  setTitle: (title: string | null) => void;
}

const CrumbContext = createContext<CrumbState>({ title: null, setTitle: () => undefined });

export function CrumbProvider({ children }: { children: ReactNode }) {
  const [title, setTitle] = useState<string | null>(null);
  return <CrumbContext.Provider value={{ title, setTitle }}>{children}</CrumbContext.Provider>;
}

/** Replaces the last breadcrumb (for example with the agent's name) while the page is mounted. */
export function useCrumbTitle(title: string | undefined): void {
  const { setTitle } = useContext(CrumbContext);
  useEffect(() => {
    if (!title) return;
    setTitle(title);
    return () => setTitle(null);
  }, [title, setTitle]);
}

export function useCrumbOverride(): string | null {
  return useContext(CrumbContext).title;
}
