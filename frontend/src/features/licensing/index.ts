import { lazyPage, type FeatureModule } from "@/app/featureModule";

export const licensingFeature: FeatureModule = {
  id: "licensing",
  nav: { label: "Modules & licenses", group: "Admin", icon: "modules", path: "/admin/modules" },
  actions: ["licensing.module.read", "licensing.grant.read", "licensing.grant.write"],
  routes: [
    {
      path: "admin/modules",
      handle: { crumb: "Modules & licenses" },
      lazy: lazyPage(() => import("./pages/ModulesPage"), "ModulesPage"),
    },
  ],
};
