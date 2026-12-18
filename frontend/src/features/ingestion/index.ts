import { lazyPage, type FeatureModule } from "@/app/featureModule";

export const ingestionFeature: FeatureModule = {
  id: "ingestion",
  nav: { label: "Ingestion", group: "Operate", icon: "ingestion", path: "/ingestion" },
  actions: ["ingestion.sources.read", "ingestion.imports.run"],
  routes: [
    {
      path: "ingestion",
      handle: { crumb: "Ingestion" },
      lazy: lazyPage(() => import("./pages/IngestionPage"), "IngestionPage"),
    },
  ],
};
