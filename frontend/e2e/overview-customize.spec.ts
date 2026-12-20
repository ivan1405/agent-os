import { expect, test } from "@playwright/test";
import { signIn } from "./support";

test("customizes chart order and width and saves an equal-width single row", async ({
  page,
}, info) => {
  const desktop = info.project.name === "desktop";
  await signIn(page, "ada@northwind.example", "/overview?theme=a");
  await page.getByRole("button", { name: "Customize" }).click();
  const grid = page.getByRole("list", { name: "Chart cards" });
  const cards = grid.getByRole("listitem").filter({ has: page.getByRole("heading") });
  const daily = grid.getByRole("listitem", { name: "Daily spend", exact: true });
  const assistants = grid.getByRole("listitem", { name: "AI assistants", exact: true });
  if (desktop) {
    const handle = assistants.getByTitle("Drag AI assistants");
    await handle.hover();
    const bounds = await handle.boundingBox();
    if (!bounds) throw new Error("Chart drag handle is not visible");
    await page.mouse.down();
    await page.mouse.move(bounds.x + bounds.width / 2 - 12, bounds.y + bounds.height / 2, {
      steps: 4,
    });
    await daily.getByRole("heading").hover();
    await daily.getByRole("heading").hover({ position: { x: 5, y: 5 } });
    await page.mouse.up();
  } else {
    await assistants.getByRole("button", { name: "Move AI assistants earlier" }).click();
    await assistants.getByRole("button", { name: "Move AI assistants earlier" }).click();
  }
  await expect(cards.first()).toHaveAccessibleName("AI assistants");
  await daily.getByRole("combobox", { name: "Daily spend size" }).selectOption("full");
  await expect
    .poll(async () => (await daily.boundingBox())?.width)
    .toBeGreaterThanOrEqual((await grid.boundingBox())!.width - 1);
  if (desktop && process.env.OVERVIEW_CUSTOMIZE_SCREENSHOT) {
    await daily.getByRole("combobox", { name: "Daily spend size" }).selectOption("wide");
    await page
      .getByRole("region", { name: "Overview charts" })
      .getByRole("heading", {
        name: "Spend & usage charts",
      })
      .evaluate((heading) => heading.scrollIntoView({ block: "center" }));
    await page.screenshot({ path: process.env.OVERVIEW_CUSTOMIZE_SCREENSHOT });
  }
  await page.getByRole("combobox", { name: "Layout", exact: true }).selectOption("row");
  await expect.poll(() => grid.evaluate((el) => el.scrollWidth > el.clientWidth)).toBe(true);
  const widths = await Promise.all([daily.boundingBox(), assistants.boundingBox()]);
  expect(widths[0]?.width).toBe(widths[1]?.width);
  await page.reload();
  await expect(cards.first()).toHaveAccessibleName("AI assistants");
  await page.getByRole("button", { name: "Customize" }).click();
  await expect(page.getByRole("combobox", { name: "Layout", exact: true })).toHaveValue("row");
  await page.getByRole("button", { name: "Reset layout" }).click();
  await expect(cards.first()).toHaveAccessibleName("Daily spend");
});
