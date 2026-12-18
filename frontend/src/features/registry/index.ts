import { lazyPage, type FeatureModule } from "@/app/featureModule";

export const registryFeature: FeatureModule = {
  id: "registry",
  nav: { label: "Registry", group: "Discover", icon: "registry", path: "/registry" },
  actions: ["registry.agents.read", "registry.agents.register"],
  routes: [
    {
      path: "registry",
      handle: { crumb: "Registry" },
      children: [
        { index: true, lazy: lazyPage(() => import("./pages/RegistryPage"), "RegistryPage") },
        {
          path: "new",
          handle: { crumb: "Register agent" },
          lazy: lazyPage(() => import("./pages/RegisterAgentPage"), "RegisterAgentPage"),
        },
        {
          path: "import",
          handle: { crumb: "Import Agent Card" },
          lazy: lazyPage(() => import("./pages/ImportCardPage"), "ImportCardPage"),
        },
        {
          path: ":agentId",
          handle: { crumb: "Agent" },
          lazy: lazyPage(() => import("./pages/AgentDetailPage"), "AgentDetailPage"),
        },
      ],
    },
  ],
};
