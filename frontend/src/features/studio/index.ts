import { lazyPage, type FeatureModule } from "@/app/featureModule";

export const studioFeature: FeatureModule = {
  id: "studio",
  nav: { label: "Studio", group: "Build", icon: "studio", path: "/studio" },
  actions: ["studio.draft.read", "studio.draft.write", "studio.draft.publish"],
  routes: [
    {
      path: "studio",
      handle: { crumb: "Studio" },
      children: [
        { index: true, lazy: lazyPage(() => import("./pages/StudioListPage"), "StudioListPage") },
        {
          path: ":draftId",
          handle: { crumb: "Draft" },
          lazy: lazyPage(() => import("./pages/StudioEditorPage"), "StudioEditorPage"),
        },
      ],
    },
  ],
};
