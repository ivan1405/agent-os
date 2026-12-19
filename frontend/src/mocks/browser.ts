/** AGENTOS_MOCK_LAYER — loaded only by `vite --mode mocks`, the Playwright smoke suite's server. */
import { setupWorker } from "msw/browser";
import { db, type MockSession } from "./db";
import { handlers } from "./handlers";

const SESSION_KEY = "agentos.mocks.session";
const UNAVAILABLE_KEY = "agentos.mocks.unavailable";

export async function startMockApi(): Promise<void> {
  try {
    const saved = window.sessionStorage.getItem(SESSION_KEY);
    if (saved) db.session = JSON.parse(saved) as MockSession;
    // Simulate stopped optional services, e.g. localStorage["agentos.mocks.unavailable"] = "evaluations,finops".
    const down = window.localStorage.getItem(UNAVAILABLE_KEY);
    if (down)
      db.unavailable = new Set(
        down
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
      );
  } catch {
    // Storage disabled: the mock session lasts for this page load only.
  }
  db.latencyMs = 250;
  const worker = setupWorker(...handlers);
  worker.events.on("response:mocked", () => {
    try {
      if (db.session) window.sessionStorage.setItem(SESSION_KEY, JSON.stringify(db.session));
      else window.sessionStorage.removeItem(SESSION_KEY);
    } catch {
      // Ignore: see above.
    }
  });
  await worker.start({ onUnhandledRequest: "bypass", quiet: true });
}
