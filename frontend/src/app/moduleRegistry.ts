import { distributionFeature } from "@/features/distribution";
import { evaluationsFeature } from "@/features/evaluations";
import { finopsFeature } from "@/features/finops";
import { governanceFeature } from "@/features/governance";
import { identityFeature } from "@/features/identity";
import { ingestionFeature } from "@/features/ingestion";
import { licensingFeature } from "@/features/licensing";
import { marketplaceFeature } from "@/features/marketplace";
import { registryFeature } from "@/features/registry";
import { runtimeFeature } from "@/features/runtime";
import { studioFeature } from "@/features/studio";
import type { FeatureModule } from "./featureModule";

/**
 * Every feature the shell can mount. Order is sidebar order within a group. Capabilities decide at
 * runtime which of them a principal sees; adding a module never requires editing the shell.
 */
export const features: readonly FeatureModule[] = [
  registryFeature,
  marketplaceFeature,
  studioFeature,
  runtimeFeature,
  finopsFeature,
  ingestionFeature,
  evaluationsFeature,
  governanceFeature,
  distributionFeature,
  licensingFeature,
  identityFeature,
];
