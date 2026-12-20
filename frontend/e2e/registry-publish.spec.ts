import { join } from "node:path";
import { expect, test } from "@playwright/test";
import { openNav, signIn } from "./support";

const admin = "ada@northwind.example";

test("publishes an external agent without a version directly from the default Registry cards", async ({
  page,
}, testInfo) => {
  const screenshots =
    testInfo.project.name === "desktop" && process.env.REGISTRY_PUBLISH_SCREENSHOTS;
  const agent = "External workspace support agent";
  await signIn(page, admin, "/registry/new?theme=a");
  await page.getByLabel("Name").fill(agent);
  await page.getByLabel("Description").fill("Imported coding sessions from the development team.");
  await page.getByRole("button", { name: "Register agent" }).click();
  await expect(page.getByRole("heading", { name: agent, level: 1 })).toBeVisible();
  await (await openNav(page)).getByRole("link", { name: "Registry", exact: true }).click();
  await expect(page.getByRole("radio", { name: "Cards" })).toBeChecked();
  const cards = page.getByRole("list", { name: "Agents" });
  await expect(cards.getByRole("heading", { level: 3 }).first()).toBeVisible();
  if (screenshots) await page.screenshot({ path: join(screenshots, "registry-cards.png") });
  await page.getByRole("searchbox", { name: "Filter agents" }).fill(agent);
  await expect(page).toHaveURL((url) => url.searchParams.get("q") === agent);
  const card = cards.getByRole("listitem").filter({ has: page.getByRole("link", { name: agent }) });
  await expect(card.getByText("Not published", { exact: true })).toBeVisible();
  const publish = card.getByRole("button", { name: `Publish ${agent} to marketplace` });
  await expect(publish).toBeEnabled();
  if (screenshots) await card.screenshot({ path: join(screenshots, "external-publish.png") });
  await publish.click();
  await expect(card.getByText("Listed", { exact: true })).toBeVisible();
  await expect(card.getByText("v1", { exact: true })).toBeVisible();
  await expect(publish).toHaveCount(0);
  if (screenshots) await card.screenshot({ path: join(screenshots, "external-listed.png") });
});

test("ranks visible agents by token usage next to daily spend", async ({ page }, testInfo) => {
  await signIn(page, admin, "/overview?theme=a");
  const ranking = page.getByRole("list", { name: "Most used agents" });
  const entries = ranking.getByRole("listitem");
  await expect(entries).toHaveCount(5);
  await expect(entries.first().getByRole("link")).toHaveAttribute("href", /^\/registry\//);
  await expect(entries.first()).toContainText(/\btokens\b/);
  await expect(entries.first().getByText(/USD$/)).toBeVisible();
  const totals = (await entries.allTextContents()).map((entry) => {
    const [, amount, unit] = /([\d.]+)([KMBT]?) tokens/.exec(entry) ?? [];
    return Number(amount) * (unit ? 1000 ** ("KMBT".indexOf(unit) + 1) : 1);
  });
  expect(totals.every((total) => Number.isFinite(total) && total > 0)).toBe(true);
  expect(totals).toEqual([...totals].sort((a, b) => b - a));
  await expect(page.getByRole("figure", { name: "Daily spend trend" })).toBeVisible();
  const screenshots =
    testInfo.project.name === "desktop" && process.env.REGISTRY_PUBLISH_SCREENSHOTS;
  if (screenshots) await page.screenshot({ path: join(screenshots, "overview-usage.png") });
});
