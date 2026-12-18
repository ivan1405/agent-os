import { lazyPage, type FeatureModule } from "@/app/featureModule";

export const runtimeFeature: FeatureModule = {
  id: "runtime",
  nav: { label: "Runs", group: "Build", icon: "runs", path: "/runs" },
  actions: ["runtime.run.read", "runtime.run.create"],
  routes: [
    {
      path: "runs",
      handle: { crumb: "Runs" },
      children: [
        { index: true, lazy: lazyPage(() => import("./pages/RunsPage"), "RunsPage") },
        {
          path: ":runId",
          handle: { crumb: "Run" },
          lazy: lazyPage(() => import("./pages/RunDetailPage"), "RunDetailPage"),
        },
      ],
    },
  ],
};
