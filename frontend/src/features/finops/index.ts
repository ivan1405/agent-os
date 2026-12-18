import { lazyPage, type FeatureModule } from "@/app/featureModule";

export const finopsFeature: FeatureModule = {
  id: "finops",
  nav: [
    { label: "Usage & cost", group: "Operate", icon: "usage", path: "/usage" },
    { label: "Budgets & rates", group: "Operate", icon: "budgets", path: "/budgets" },
  ],
  actions: ["finops.cost.read", "finops.budget.read", "finops.budget.write"],
  routes: [
    {
      path: "usage",
      handle: { crumb: "Usage & cost" },
      lazy: lazyPage(() => import("./pages/UsagePage"), "UsagePage"),
    },
    {
      path: "budgets",
      handle: { crumb: "Budgets & rates" },
      lazy: lazyPage(() => import("./pages/BudgetsPage"), "BudgetsPage"),
    },
  ],
};
