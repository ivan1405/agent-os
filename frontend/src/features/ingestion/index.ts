import { lazyPage, type FeatureModule } from "@/app/featureModule";

export const ingestionFeature: FeatureModule = {
  id: "ingestion",
  nav: { label: "Ingestion", group: "Operate", icon: "ingestion", path: "/ingestion" },
  actions: ["ingestion.sources.read", "ingestion.imports.run"],
  routes: [
    {
      path: "ingestion",
      handle: { crumb: "Ingestion" },
      children: [
        { index: true, lazy: lazyPage(() => import("./pages/IngestionPage"), "IngestionPage") },
        {
          path: "sessions/:sessionId",
          handle: { crumb: "Session" },
          lazy: lazyPage(() => import("./pages/SessionDetailPage"), "SessionDetailPage"),
        },
        {
          path: "projects/:projectKey",
          handle: { crumb: "Project" },
          lazy: lazyPage(() => import("./pages/ProjectDetailPage"), "ProjectDetailPage"),
        },
      ],
    },
  ],
};
