import { authHandlers } from "./handlers/auth";
import { distributionHandlers } from "./handlers/distribution";
import { evaluationHandlers } from "./handlers/evaluations";
import { finopsHandlers } from "./handlers/finops";
import { governanceHandlers } from "./handlers/governance";
import { identityHandlers } from "./handlers/identity";
import { ingestionHandlers } from "./handlers/ingestion";
import { licensingHandlers } from "./handlers/licensing";
import { marketplaceHandlers } from "./handlers/marketplace";
import { registryHandlers } from "./handlers/registry";
import { runtimeHandlers } from "./handlers/runtime";
import { studioHandlers } from "./handlers/studio";

export const handlers = [
  ...authHandlers,
  ...registryHandlers,
  ...marketplaceHandlers,
  ...studioHandlers,
  ...runtimeHandlers,
  ...ingestionHandlers,
  ...finopsHandlers,
  ...evaluationHandlers,
  ...governanceHandlers,
  ...distributionHandlers,
  ...licensingHandlers,
  ...identityHandlers,
];
