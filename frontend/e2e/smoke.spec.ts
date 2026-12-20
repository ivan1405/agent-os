import { expect, test } from "@playwright/test";
import { openNav, signIn } from "./support";

test("lands on overview and browses workspace spend and catalog", async ({ page }) => {
  await signIn(page, "ada@northwind.example", "/");
  await expect(page).toHaveURL(/\/overview$/);
  await expect(page.getByRole("heading", { level: 1, name: "Overview" })).toBeVisible();
  await expect(page.getByText("Priced spend", { exact: true }).first()).toBeVisible();
  await expect(page.getByText("visible agents", { exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Recent marketplace shares" })).toBeVisible();
  await page.getByLabel("Spend period").selectOption("7d");
  await expect(page.getByRole("figure", { name: "Daily spend trend" })).toBeVisible();
});

test("signs in, browses the registry and opens an agent", async ({ page }) => {
  await signIn(page, "ada@northwind.example", "/registry?view=table");
  await expect(page.getByRole("heading", { level: 1, name: "Registry" })).toBeVisible();
  const agents = page.getByRole("region", { name: "Agents" });
  await agents.getByRole("link", { name: "Invoice Triage" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Invoice Triage" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Evaluation runs" })).toBeVisible();
});

test("runs a Studio draft and shows the exact version and mode", async ({ page }) => {
  await signIn(page, "grace@northwind.example", "/studio");
  const drafts = page.getByRole("region", { name: "Drafts" });
  await drafts
    .getByRole("row")
    .filter({ has: page.getByRole("cell", { name: /^v\d+$/ }) })
    .first()
    .getByRole("link")
    .first()
    .click();
  await expect(page.getByText(/^Draft \S+ · (saved|unsaved changes)$/)).toBeVisible();
  await page.getByRole("button", { name: "Run", exact: true }).click();
  await expect(page.getByText("Ran", { exact: true })).toBeVisible();
  await expect(page.getByText("Mode", { exact: true }).first()).toBeVisible();
});

test("shows usage with cost, time zone and freshness", async ({ page }) => {
  await signIn(page, "ada@northwind.example", "/usage");
  await expect(page.getByRole("heading", { level: 1, name: "Usage & cost" })).toBeVisible();
  await expect(page.getByText("Estimated cost", { exact: true })).toBeVisible();
  await expect(page.getByLabel("Time zone")).toBeVisible();
  await expect(page.getByRole("figure", { name: "Spend over time by team" })).toBeVisible();
  await page.getByRole("list", { name: "Teams" }).getByRole("button").first().click();
  await expect(page).toHaveURL(/team=/);
  await expect(page.getByRole("heading", { name: /^Inside / })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Spend scope" })).toBeVisible();
});

test("hides actions a viewer cannot take", async ({ page }) => {
  await signIn(page, "alan@northwind.example", "/registry");
  await expect(page.getByRole("heading", { level: 1, name: "Registry" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Invoice Triage" }).first()).toBeVisible();
  await expect(page.getByRole("link", { name: /Register agent/ })).toHaveCount(0);
});

test("switches tenant without showing the previous tenant's data", async ({ page }) => {
  await signIn(page, "linus@both.example", "/registry");
  await expect(page.getByRole("link", { name: "Invoice Triage" }).first()).toBeVisible();
  await openNav(page);
  await page.getByRole("button", { name: /^Organization: Northwind Labs/ }).click();
  await page.getByRole("menuitem", { name: /Contoso Retail/ }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Overview" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Spend insights unavailable" })).toBeVisible();
  await openNav(page);
  await expect(page.getByRole("button", { name: /^Organization: Contoso Retail/ })).toBeVisible();
  await expect(page.getByRole("link", { name: "Invoice Triage" })).toHaveCount(0);
});

test("navigates with the sidebar or the mobile drawer", async ({ page }) => {
  await signIn(page, "ada@northwind.example", "/registry");
  const nav = await openNav(page);
  await nav.getByRole("link", { name: /Usage & cost/ }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Usage & cost" })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Breadcrumb" })).toBeVisible();
});

test("tells the user when the browser goes offline", async ({ page, context }) => {
  await signIn(page, "ada@northwind.example", "/registry");
  await expect(page.getByRole("heading", { level: 1, name: "Registry" })).toBeVisible();
  await context.setOffline(true);
  await expect(page.getByText(/You are offline/)).toBeVisible();
  await context.setOffline(false);
  await expect(page.getByText(/You are offline/)).toBeHidden();
});

test("unknown pages offer a way back", async ({ page }) => {
  await signIn(page, "ada@northwind.example", "/no-such-page");
  await expect(page.getByRole("heading", { level: 1, name: /not found/i })).toBeVisible();
});
