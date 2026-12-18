import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterAll, afterEach, beforeAll } from "vitest";
import { resetDb } from "@/mocks/db";
import { server } from "@/mocks/node";

// jsdom lacks these browser APIs; Radix and the shell use them.
if (!window.matchMedia) {
  window.matchMedia = (query: string) =>
    ({
      matches: false,
      media: query,
      onchange: null,
      addListener: () => undefined,
      removeListener: () => undefined,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      dispatchEvent: () => false,
    }) as MediaQueryList;
}
class NoopObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??= NoopObserver as unknown as typeof ResizeObserver;
window.HTMLElement.prototype.scrollIntoView ??= () => undefined;
window.HTMLElement.prototype.hasPointerCapture ??= () => false;
window.HTMLElement.prototype.releasePointerCapture ??= () => undefined;

// React Router builds Requests with jsdom's AbortSignal, which Node's Request rejects. Tests do not
// rely on aborting navigations, so such signals are dropped (an already-aborted one stays aborted).
const NativeRequest = globalThis.Request;
const acceptsSignal = (signal: AbortSignal) => {
  try {
    new NativeRequest("http://localhost/", { signal });
    return true;
  } catch {
    return false;
  }
};
globalThis.Request = class extends NativeRequest {
  constructor(input: RequestInfo | URL, init?: RequestInit) {
    if (init?.signal && !acceptsSignal(init.signal)) {
      const aborted = init.signal.aborted ? AbortSignal.abort() : undefined;
      init = { ...init, signal: aborted && acceptsSignal(aborted) ? aborted : undefined };
    }
    super(input, init);
  }
};

// jsdom's FormData and File are invisible to Node's fetch, which would send multipart uploads as
// "[object FormData]"; use Node's own so MSW receives the parts the browser would send.
const nativeForm = await new Response("a=1", {
  headers: { "Content-Type": "application/x-www-form-urlencoded" },
}).formData();
globalThis.FormData = nativeForm.constructor as typeof FormData;
globalThis.File = (await import("node:buffer")).File as unknown as typeof File;

beforeAll(() => server.listen({ onUnhandledRequest: "error" }));
afterEach(() => {
  cleanup();
  server.resetHandlers();
  resetDb();
  window.localStorage.clear();
  window.sessionStorage.clear();
});
afterAll(() => server.close());
