import { lazyPage, type FeatureModule } from "@/app/featureModule";

export const marketplaceFeature: FeatureModule = {
  id: "marketplace",
  nav: { label: "Marketplace", group: "Discover", icon: "marketplace", path: "/marketplace" },
  actions: [
    "marketplace.listings.read",
    "marketplace.listings.launch",
    "marketplace.community.participate",
  ],
  routes: [
    {
      path: "marketplace",
      handle: { crumb: "Marketplace" },
      lazy: lazyPage(() => import("./pages/MarketplacePage"), "MarketplacePage"),
    },
  ],
};
