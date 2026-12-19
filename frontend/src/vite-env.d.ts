/// <reference types="vite/client" />

/** True only in `vite --mode mocks` (the Playwright smoke suite); false for `npm run dev` and builds. */
declare const __AGENTOS_MOCKS__: boolean;
