import { lazyPage, type FeatureModule } from "@/app/featureModule";

export const distributionFeature: FeatureModule = {
  id: "distribution",
  nav: { label: "Channels", group: "Govern", icon: "channels", path: "/channels" },
  actions: ["distribution.channels.read", "distribution.channels.manage"],
  routes: [
    {
      path: "channels",
      handle: { crumb: "Channels" },
      children: [
        { index: true, lazy: lazyPage(() => import("./pages/ChannelsPage"), "ChannelsPage") },
        {
          path: ":channelId",
          handle: { crumb: "Channel" },
          lazy: lazyPage(() => import("./pages/ChannelDetailPage"), "ChannelDetailPage"),
        },
      ],
    },
  ],
};
