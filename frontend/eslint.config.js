import js from "@eslint/js";
import jsxA11y from "eslint-plugin-jsx-a11y";
import reactHooks from "eslint-plugin-react-hooks";
import globals from "globals";
import tseslint from "typescript-eslint";

export default tseslint.config(
  {
    ignores: ["dist", "coverage", "playwright-report", "test-results", "src/lib/api/generated"],
  },
  {
    files: ["**/*.{ts,tsx}"],
    extends: [js.configs.recommended, ...tseslint.configs.strict, jsxA11y.flatConfigs.recommended],
    plugins: { "react-hooks": reactHooks },
    languageOptions: { ecmaVersion: 2022, globals: { ...globals.browser } },
    rules: {
      ...reactHooks.configs.recommended.rules,
      "@typescript-eslint/consistent-type-imports": "error",
      "@typescript-eslint/no-unused-vars": ["error", { argsIgnorePattern: "^_" }],
      "no-console": ["error", { allow: ["warn", "error", "info"] }],
      // Scrollable regions must be reachable by keyboard (WCAG 2.1.1).
      "jsx-a11y/no-noninteractive-tabindex": ["error", { tags: [], roles: ["tabpanel", "region"] }],
    },
  },
  {
    // Fixtures index into arrays they just built; noUncheckedIndexedAccess makes `!` the clear form.
    files: ["src/mocks/**", "src/test/**", "src/**/*.test.{ts,tsx}", "e2e/**", "e2e-stack/**"],
    rules: { "@typescript-eslint/no-non-null-assertion": "off" },
  },
  {
    // The mock layer is development and test tooling. Application code never imports it, so
    // production bundles cannot contain it (scripts/check-dist.mjs verifies the build output).
    files: ["src/**/*.{ts,tsx}"],
    ignores: ["src/main.tsx", "src/mocks/**", "src/test/**", "src/**/*.test.{ts,tsx}"],
    rules: {
      "no-restricted-imports": [
        "error",
        {
          patterns: [
            {
              group: ["@/mocks", "@/mocks/*", "**/mocks/*"],
              message: "Application code must not import the mock layer.",
            },
          ],
        },
      ],
    },
  },
  {
    files: ["*.{js,ts,mjs}", "scripts/**", "e2e/**"],
    languageOptions: { globals: { ...globals.node } },
  },
);
