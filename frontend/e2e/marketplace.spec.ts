import { join } from "node:path";
import { expect, test } from "@playwright/test";
import { openNav, signIn } from "./support";

test("shares from My agents and uses the community feed", async ({ page }, testInfo) => {
  const screenshots = testInfo.project.name === "desktop" && process.env.MARKETPLACE_SCREENSHOTS;
  await signIn(page, "ada@northwind.example", "/registry?tab=mine&view=cards");
  const agent = "Translation Reviewer";
  const share = page.getByRole("button", { name: `Publish ${agent} to marketplace` });
  await expect(share).toBeEnabled();
  if (screenshots)
    await page.screenshot({ path: join(screenshots, "my-agents-share.png"), fullPage: true });
  await page.getByLabel("Group by:").selectOption("kind");
  await expect(page).toHaveURL((url) => url.searchParams.get("group") === "kind");
  const partners = page.getByRole("region", { name: "Partner", exact: true });
  await page.getByRole("radio", { name: "List" }).click();
  await expect(partners.getByRole("table").filter({ has: share })).toBeVisible();
  await expect(share).toBeEnabled();
  await page.getByRole("radio", { name: "Cards" }).click();
  await expect(partners.getByRole("list", { name: "Agents" }).filter({ has: share })).toBeVisible();
  await share.click();
  await expect(
    page
      .getByRole("listitem")
      .filter({ has: page.getByRole("link", { name: agent, exact: true }) })
      .getByText("Listed", { exact: true }),
  ).toBeVisible();

  await (await openNav(page)).getByRole("link", { name: "Marketplace" }).click();
  const posts = page.getByRole("list", { name: "Listings" });
  const post = posts
    .getByRole("listitem")
    .filter({ has: page.getByRole("link", { name: agent, exact: true }) });
  await expect(post).toBeVisible();
  if (screenshots) await page.screenshot({ path: join(screenshots, "marketplace-feed.png") });
  await post.getByRole("button", { name: /^Like /, pressed: false }).click();
  await expect(post.getByRole("button", { name: /^Like /, pressed: true })).toBeVisible();
  await post.getByRole("button", { name: /^Comments on / }).click();
  const discussion = page.getByRole("dialog", { name: /^Discussion/ });
  await discussion
    .getByRole("textbox", { name: "Write a comment" })
    .fill("Our team found this helpful for weekly reviews.");
  await discussion.getByRole("button", { name: "Post comment" }).click();
  await expect(
    discussion
      .getByRole("list", { name: "Discussion comments" })
      .getByText("Our team found this helpful for weekly reviews."),
  ).toBeVisible();
  if (screenshots) await page.screenshot({ path: join(screenshots, "marketplace-discussion.png") });
  await discussion.getByRole("button", { name: "Done", exact: true }).click();
  await post.getByRole("button", { name: `Launch ${agent}` }).click();
  const launch = page.getByRole("dialog", { name: `Launch ${agent}` });
  await launch.getByRole("button", { name: "Launch", exact: true }).click();
  await expect(launch.getByText(/Authorized for|Connect your client/)).toBeVisible();
  await launch.getByRole("button", { name: "Close", exact: true }).last().click();
  await expect(post.getByText("1 member authorized")).toBeVisible();
});
