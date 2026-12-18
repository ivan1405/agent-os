import { readFileSync } from "node:fs";
import { expect, type Page } from "@playwright/test";

const devAccounts = JSON.parse(
  readFileSync(new URL("../../contracts/auth/dev-accounts.json", import.meta.url), "utf8"),
) as { password: string };

/** Signs in through the form (mock API) and waits for the requested page. */
export async function signIn(page: Page, email: string, path = "/registry") {
  await page.goto(path);
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(devAccounts.password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Sign in" })).toBeHidden();
}

/** On narrow screens the sidebar is a drawer behind the menu button. */
export async function openNav(page: Page) {
  const menu = page.getByRole("button", { name: "Open navigation" });
  if (await menu.isVisible()) await menu.click();
  return page.getByRole("navigation", { name: "Main" });
}
