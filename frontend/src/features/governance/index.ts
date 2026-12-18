import { lazyPage, type FeatureModule } from "@/app/featureModule";

export const governanceFeature: FeatureModule = {
  id: "governance",
  nav: { label: "Approvals", group: "Govern", icon: "approvals", path: "/approvals" },
  actions: [
    "governance.policy.read",
    "governance.policy.write",
    "governance.approval.read",
    "governance.approval.request",
    "governance.approval.decide",
    "governance.audit.read",
  ],
  routes: [
    {
      path: "approvals",
      handle: { crumb: "Approvals" },
      lazy: lazyPage(() => import("./pages/ApprovalsPage"), "ApprovalsPage"),
    },
  ],
};
