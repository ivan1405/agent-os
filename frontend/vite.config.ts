import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { fileURLToPath, URL } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { loadEnv, type Plugin } from "vite";
import { defineConfig } from "vitest/config";

const require = createRequire(import.meta.url);

/** Serves the MSW worker script from node_modules during `vite` (dev) only, so it never lands in dist/. */
function mockServiceWorker(): Plugin {
  return {
    name: "agentos-mock-service-worker",
    apply: "serve",
    configureServer(server) {
      const script = readFileSync(require.resolve("msw/mockServiceWorker.js"));
      server.middlewares.use("/mockServiceWorker.js", (_req, res) => {
        res.setHeader("Content-Type", "text/javascript");
        res.end(script);
      });
    },
  };
}

export default defineConfig(({ command, mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const gateway = env.AGENTOS_GATEWAY_URL || "http://127.0.0.1:8080";
  const useMocks = command === "serve" && mode !== "gateway" && env.VITE_API_MOCKS !== "false";

  return {
    plugins: [react(), tailwindcss(), mockServiceWorker()],
    resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
    define: { __AGENTOS_MOCKS__: JSON.stringify(useMocks) },
    server: {
      port: 5173,
      proxy: useMocks
        ? undefined
        : {
            // The gateway only accepts unsafe requests from its own origin, so present as it.
            "/api": { target: gateway, changeOrigin: true, headers: { origin: gateway } },
            "/mcp": { target: gateway, changeOrigin: true, headers: { origin: gateway } },
          },
    },
    build: { target: "es2022", sourcemap: false, assetsInlineLimit: 0 },
    test: {
      environment: "jsdom",
      globals: true,
      css: false,
      setupFiles: ["src/test/setup.ts"],
      include: ["src/**/*.test.{ts,tsx}"],
      restoreMocks: true,
    },
  };
});
