/** AGENTOS_MOCK_LAYER — the same handlers for Vitest. */
import { setupServer } from "msw/node";
import { handlers } from "./handlers";

export const server = setupServer(...handlers);
