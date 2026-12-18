import { Dialog as RadixDialog } from "radix-ui";
import { FlaskConical, Menu, WifiOff, X } from "lucide-react";
import { useEffect, useState } from "react";
import { Outlet, useLocation, useNavigation } from "react-router";
import { IconButton } from "@/components/ui/Button";
import { cn } from "@/components/ui/cn";
import { useOnline } from "@/lib/hooks/useOnline";
import type { FeatureModule } from "../featureModule";
import { Breadcrumbs } from "./Breadcrumbs";
import { CrumbProvider } from "./crumbs";
import { GlobalSearch } from "./GlobalSearch";
import { Sidebar } from "./Sidebar";

const COLLAPSE_KEY = "agentos.sidebar.collapsed";

function readCollapsed(): boolean {
  try {
    return window.localStorage.getItem(COLLAPSE_KEY) === "1";
  } catch {
    return false;
  }
}

export function AppShell({ modules }: { modules: readonly FeatureModule[] }) {
  const [collapsed, setCollapsed] = useState(readCollapsed);
  const [drawer, setDrawer] = useState(false);
  const online = useOnline();
  const navigation = useNavigation();
  const location = useLocation();

  useEffect(() => setDrawer(false), [location.pathname]);

  const toggle = () => {
    setCollapsed((value) => {
      try {
        window.localStorage.setItem(COLLAPSE_KEY, value ? "0" : "1");
      } catch {
        // Storage can be unavailable (private mode); the toggle still works for this tab.
      }
      return !value;
    });
  };

  return (
    <CrumbProvider>
      <a
        href="#main"
        className="sr-only z-[70] rounded-md bg-surface px-3 py-2 text-fg focus:not-sr-only focus:fixed focus:top-2 focus:left-2"
      >
        Skip to content
      </a>
      <div
        className={cn(
          "grid min-h-dvh grid-cols-1 lg:grid-cols-[var(--sidebar-w)_minmax(0,1fr)]",
          collapsed ? "[--sidebar-w:64px]" : "[--sidebar-w:248px]",
        )}
      >
        <aside
          aria-label="Sidebar"
          className="sticky top-0 hidden h-dvh border-r border-nav-line lg:block"
        >
          <Sidebar modules={modules} collapsed={collapsed} onToggleCollapsed={toggle} />
        </aside>

        <RadixDialog.Root open={drawer} onOpenChange={setDrawer}>
          <RadixDialog.Portal>
            <RadixDialog.Overlay className="fixed inset-0 z-40 bg-overlay lg:hidden" />
            <RadixDialog.Content
              aria-describedby={undefined}
              className="fixed inset-y-0 left-0 z-50 w-[min(288px,86vw)] shadow-pop lg:hidden"
            >
              <RadixDialog.Title className="sr-only">Navigation</RadixDialog.Title>
              <RadixDialog.Close
                aria-label="Close navigation"
                className="absolute top-3.5 right-3 z-10 grid size-8 place-items-center rounded-md text-nav-muted hover:text-nav-active-fg"
              >
                <X aria-hidden="true" className="size-4" />
              </RadixDialog.Close>
              <Sidebar modules={modules} onNavigate={() => setDrawer(false)} />
            </RadixDialog.Content>
          </RadixDialog.Portal>
        </RadixDialog.Root>

        <div className="flex min-w-0 flex-col">
          <header className="sticky top-0 z-30 flex h-14 items-center gap-3 border-b border-line bg-topbar-bg px-3 sm:px-5">
            <IconButton
              label="Open navigation"
              className="lg:hidden"
              onClick={() => setDrawer(true)}
            >
              <Menu aria-hidden="true" />
            </IconButton>
            <div className="min-w-0 flex-1 lg:max-w-[40%]">
              <Breadcrumbs />
            </div>
            <div className="ml-auto flex min-w-0 flex-1 items-center justify-end gap-2">
              <GlobalSearch modules={modules} />
              {__AGENTOS_MOCKS__ ? (
                <span
                  title="Pages use the typed mock API (MSW). Data is sample data."
                  className="hidden shrink-0 items-center gap-1 rounded-sm border border-warn-line bg-warn-bg px-2 py-0.5 text-xs font-medium text-warn-fg md:inline-flex"
                >
                  <FlaskConical aria-hidden="true" className="size-3.5" />
                  Sample data
                </span>
              ) : null}
            </div>
          </header>
          {navigation.state === "loading" ? (
            <div
              role="progressbar"
              aria-label="Loading page"
              className="h-0.5 animate-pulse bg-accent"
            />
          ) : null}
          {!online ? (
            <div
              role="status"
              className="flex items-center gap-2 border-b border-warn-line bg-warn-bg px-5 py-2 text-sm text-warn-fg"
            >
              <WifiOff aria-hidden="true" className="size-4" />
              You are offline. Showing the last loaded data; changes are disabled until you
              reconnect.
            </div>
          ) : null}
          <main id="main" tabIndex={-1} className="min-w-0 flex-1 outline-none">
            <Outlet />
          </main>
        </div>
      </div>
    </CrumbProvider>
  );
}
