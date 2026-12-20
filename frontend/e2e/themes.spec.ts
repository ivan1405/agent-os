import { expect, test } from "@playwright/test";
import { signIn } from "./support";

const THEMES = [
  ["a", "A-parser-navy"],
  ["b", "B-operator-dark"],
  ["c", "C-quiet-workspace"],
] as const;

test.describe("theme screenshots", () => {
  test.skip(({ isMobile }) => isMobile, "Screenshots are taken at desktop size.");

  for (const [theme, name] of THEMES) {
    test(`${name}: Registry, Studio and Usage`, async ({ page }, info) => {
      const shot = (page_: string) => info.outputPath(`${name}-${page_}.png`);
      await signIn(page, "ada@northwind.example", `/registry?theme=${theme}`);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await expect(page.getByRole("link", { name: "Invoice Triage" }).first()).toBeVisible();
      await expect(page.getByRole("heading", { name: "Discovered agents" })).toBeVisible();
      await expect(page.getByRole("tab", { name: "My agents" })).toBeVisible();
      for (const name of ["Anthropic", "OpenAI", "Parser"]) {
        const mark = page.getByRole("img", { name, exact: true }).first();
        await expect(mark).not.toHaveJSProperty("naturalWidth", 0);
      }
      await page.screenshot({ path: shot("registry") });

      await page.goto("/studio");
      await page.locator("main").getByRole("link").filter({ hasText: /\w/ }).first().click();
      await page.getByRole("button", { name: "Run", exact: true }).click();
      await expect(page.getByText("Ran", { exact: true })).toBeVisible();
      await page.screenshot({ path: shot("studio") });

      await page.goto("/usage");
      await expect(page.getByText("Estimated cost", { exact: true })).toBeVisible();
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await page.waitForTimeout(500);
      await page.screenshot({ path: shot("usage") });

      await page.goto("/overview");
      await expect(page.getByRole("figure", { name: "Daily spend trend" })).toBeVisible();
      await expect(page.getByText("visible agents", { exact: true })).toBeVisible();
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await page.screenshot({ path: shot("overview"), fullPage: true });
    });
  }
});
