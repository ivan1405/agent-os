import { lazyPage, type FeatureModule } from "@/app/featureModule";

export const evaluationsFeature: FeatureModule = {
  id: "evaluations",
  nav: { label: "Evaluations", group: "Govern", icon: "evaluations", path: "/evaluations" },
  actions: [
    "evaluations.dataset.read",
    "evaluations.dataset.write",
    "evaluations.run.read",
    "evaluations.run.create",
    "evaluations.run.live",
  ],
  routes: [
    {
      path: "evaluations",
      handle: { crumb: "Evaluations" },
      lazy: lazyPage(() => import("./pages/EvaluationsPage"), "EvaluationsPage"),
    },
  ],
};
