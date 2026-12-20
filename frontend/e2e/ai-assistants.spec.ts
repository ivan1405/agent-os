import { join } from "node:path";
import { expect, test } from "@playwright/test";
import { signIn } from "./support";

test("keeps AI assistants separate across Registry, Overview and Usage", async ({ page }, info) => {
  const screenshots = info.project.name === "desktop" && process.env.ASSISTANT_SCREENSHOTS;
  await signIn(page, "ada@northwind.example", "/registry?theme=a");
  const assistants = page.getByRole("region", { name: "AI assistants" });
  await assistants.getByRole("button", { name: "Register Claude Code" }).click();
  await expect(assistants.getByRole("link", { name: /Claude Code/ })).toBeVisible();
  await expect(
    page.getByRole("list", { name: "Agents", exact: true }).getByText("Claude Code"),
  ).toHaveCount(0);
  if (screenshots)
    await page.screenshot({ path: join(screenshots, "registry-assistants.png"), fullPage: true });
  await page.goto("/overview?theme=a");
  const ranking = page.getByRole("list", { name: "AI assistants", exact: true });
  await expect(ranking.getByRole("listitem").filter({ hasText: "Claude Code" })).toContainText(
    "tokens",
  );
  await expect(page.getByRole("list", { name: "Most used agents" })).not.toContainText(
    "Claude Code",
  );
  if (screenshots) await page.screenshot({ path: join(screenshots, "overview-assistants.png") });
  await page.getByRole("link", { name: "View usage" }).click();
  await expect(page).toHaveURL(/assistants=1/);
  await expect(page.getByRole("combobox", { name: /^Tool/ })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Who spends and on what" })).toBeVisible();
  await expect(page.getByRole("row", { name: /^Claude Code / })).toBeVisible();
  await expect(page.getByRole("list", { name: "Teams" }).getByRole("button").first()).toContainText(
    /Claude Code|Codex|Copilot CLI/,
  );
  await expect(
    page.getByRole("list", { name: "Top spenders" }).getByRole("button").first(),
  ).toContainText(/Claude Code|Codex|Copilot CLI/);
  if (screenshots)
    await page.screenshot({ path: join(screenshots, "finops-assistants.png"), fullPage: true });
});
