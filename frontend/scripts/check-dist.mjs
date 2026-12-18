// Fails the build when the production bundle contains the development mock layer.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";

const root = new URL("../dist/", import.meta.url).pathname;
const forbidden = ["AGENTOS_MOCK_LAYER", "mockServiceWorker", "agentos-dev", "setupWorker"];
const problems = [];

function walk(dir) {
  for (const name of readdirSync(dir)) {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) walk(path);
    else if (/\.(js|html|css|json|map)$/.test(name)) {
      const text = readFileSync(path, "utf8");
      for (const marker of forbidden)
        if (text.includes(marker)) problems.push(`${path}: ${marker}`);
    }
  }
}

walk(root);
if (problems.length) {
  console.error("Production build contains development mocks:\n" + problems.join("\n"));
  process.exit(1);
}
console.info("dist/ is free of mock code");
