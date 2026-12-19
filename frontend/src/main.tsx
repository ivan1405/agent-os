import "@fontsource-variable/inter";
import "@fontsource/jetbrains-mono/400.css";
import "@fontsource/jetbrains-mono/500.css";
import "./styles/index.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./app/App";
import { applyTheme, resolveInitialTheme } from "./styles/ThemeProvider";

async function start(): Promise<void> {
  const theme = resolveInitialTheme();
  applyTheme(theme);
  // Smoke tests only (`vite --mode mocks`): the typed mock API. The constant is false for
  // `npm run dev` and production builds, so the bundler drops this branch and the mock layer
  // (scripts/check-dist.mjs verifies it).
  if (__AGENTOS_MOCKS__) {
    const { startMockApi } = await import("./mocks/browser");
    await startMockApi();
  }
  const root = document.getElementById("root");
  if (!root) throw new Error("Missing #root element");
  createRoot(root).render(
    <StrictMode>
      <App theme={theme} />
    </StrictMode>,
  );
}

void start();
