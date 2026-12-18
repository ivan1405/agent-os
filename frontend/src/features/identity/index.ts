import { lazyPage, type FeatureModule } from "@/app/featureModule";

/** Sign-in lives outside the shell (app/router.tsx); this feature adds tenant administration. */
export const identityFeature: FeatureModule = {
  id: "identity",
  nav: {
    label: "Members",
    group: "Admin",
    icon: "members",
    path: "/admin/members",
    requires: "identity.members.read",
  },
  actions: ["identity.members.read", "identity.members.manage"],
  routes: [
    {
      path: "admin/members",
      handle: { crumb: "Members" },
      lazy: lazyPage(() => import("./pages/MembersPage"), "MembersPage"),
    },
  ],
};
