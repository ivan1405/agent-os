import { createBrowserRouter, type RouteObject } from "react-router";
import { navEntries, type CrumbHandle, type FeatureModule } from "./featureModule";
import { FeatureGate } from "./FeatureGate";
import { features } from "./moduleRegistry";
import { AppShell } from "./shell/AppShell";
import { HomeRedirect } from "./shell/HomeRedirect";
import { NotFoundPage } from "./shell/NotFoundPage";
import { RequireSession } from "./shell/RequireSession";
import { RouteError } from "./shell/RouteError";
import { SwitchTenantPage } from "./shell/TenantSwitcher";

function featureRoute(feature: FeatureModule): RouteObject {
  const handle: CrumbHandle = { group: navEntries(feature)[0]?.group };
  return {
    id: `feature:${feature.id}`,
    element: <FeatureGate moduleId={feature.id} />,
    handle,
    children: feature.routes,
  };
}

export function appRoutes(modules: readonly FeatureModule[] = features): RouteObject[] {
  return [
    {
      // Shown while the first lazy route module loads.
      hydrateFallbackElement: <BootFallback />,
      children: [
        {
          path: "/sign-in",
          lazy: async () => ({
            Component: (await import("@/features/identity/pages/SignInPage")).SignInPage,
          }),
        },
        {
          path: "/",
          element: (
            <RequireSession>
              <AppShell modules={modules} />
            </RequireSession>
          ),
          errorElement: <RouteError />,
          children: [
            { index: true, element: <HomeRedirect modules={modules} /> },
            {
              path: "overview",
              handle: { group: "Workspace", crumb: "Overview" } satisfies CrumbHandle,
              lazy: async () => ({
                Component: (await import("@/features/overview/OverviewPage")).OverviewPage,
              }),
            },
            { path: "switch-tenant/:tenantId", element: <SwitchTenantPage /> },
            ...modules.filter((m) => m.routes.length > 0).map(featureRoute),
            { path: "*", element: <NotFoundPage /> },
          ],
        },
      ],
    },
  ];
}

function BootFallback() {
  return (
    <div role="status" className="grid min-h-screen place-items-center bg-bg text-sm text-muted">
      Loading Agent OS…
    </div>
  );
}

export function createAppRouter() {
  return createBrowserRouter(appRoutes());
}
