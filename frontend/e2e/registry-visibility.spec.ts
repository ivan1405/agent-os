import { join } from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { signIn } from "./support";

const admin = "ada@northwind.example";
const builder = "grace@northwind.example";
const invoice = "Invoice Triage";
const intake = "Invoice Intake Triage";

async function screenshot(page: Page, name: string) {
  const directory = process.env.REGISTRY_SCREENSHOTS;
  if (!directory || page.viewportSize()?.width !== 1440) return;
  await page.screenshot({ path: join(directory, `${name}.png`), animations: "disabled" });
}

test("groups the org catalog and filters by owner in both views", async ({ page }) => {
  await signIn(page, admin, "/registry?view=table");
  await page.getByLabel("Group by:").selectOption("team");
  const finance = page.getByRole("region", { name: "Finance", exact: true });
  await expect(finance.getByRole("link", { name: invoice, exact: true })).toBeVisible();
  await expect(finance.getByText(/\d+ agents?/)).toBeVisible();
  await page.getByLabel("Owner:").selectOption({ label: "Ada Lovelace (you)" });
  const operations = page.getByRole("region", { name: "Operations", exact: true });
  await expect(operations.getByRole("link", { name: intake, exact: true })).toBeVisible();
  await expect(finance).toHaveCount(0);
  await page.getByRole("radio", { name: "Cards" }).click();
  await expect(operations.getByRole("list", { name: "Agents" })).toBeVisible();
});

test("shows administrators the possible duplicate cluster and opens similar agents", async ({
  page,
}) => {
  await signIn(page, admin, "/registry?view=table&group=team");
  const panel = page.getByRole("region", { name: "Possible duplicates", exact: true });
  await expect(panel.getByText(/\d+% match/).first()).toBeVisible();
  await expect(panel.getByText(/Shared capabilities/).first()).toBeVisible();
  await expect(panel.getByRole("link", { name: intake, exact: true })).toBeVisible();
  await expect(page.getByRole("region", { name: "Finance", exact: true })).toBeVisible();
  await screenshot(page, "registry-catalog-duplicates");
  await panel.getByRole("link", { name: invoice, exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: invoice })).toBeVisible();
  const similar = page.getByRole("region", { name: "Similar agents", exact: true });
  await expect(similar.getByRole("link", { name: intake, exact: true })).toBeVisible();
  await expect(similar.getByText(/\d+% match/).first()).toBeVisible();
  await screenshot(page, "agent-detail-similar");
});

test("shows a non-blocking match on the Registry registration form", async ({ page }) => {
  await signIn(page, builder, "/registry/new");
  await page.getByLabel(/^Name/).fill("Invoice Triage Assistant");
  await page
    .getByLabel(/^Description/)
    .fill("Classifies supplier invoices and flags purchase-order mismatches for Finance review.");
  await expect(page.getByText("Check before you build")).toBeVisible();
  await expect(
    page
      .getByRole("list", { name: "Possible matches" })
      .getByRole("link", { name: invoice, exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "Register agent" })).toBeEnabled();
  await screenshot(page, "register-agent-warning");
});

test("shows a non-blocking match in the Studio new agent dialog", async ({ page }) => {
  await signIn(page, builder, "/studio");
  await page.getByRole("button", { name: "New agent" }).click();
  const dialog = page.getByRole("dialog", { name: "New agent" });
  await dialog.getByLabel(/^Name/).fill("Invoice Triage Assistant");
  await dialog
    .getByLabel("Description")
    .fill("Classifies supplier invoices and flags purchase-order mismatches.");
  await expect(dialog.getByText("Check before you build")).toBeVisible();
  await expect(dialog.getByRole("link", { name: invoice, exact: true })).toBeVisible();
  await expect(dialog.getByRole("button", { name: "Create draft" })).toBeEnabled();
  await screenshot(page, "studio-new-agent-warning");
});
