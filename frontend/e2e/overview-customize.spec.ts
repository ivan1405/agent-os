import { join } from "node:path";
import { expect, test, type Locator } from "@playwright/test";
import { signIn } from "./support";

async function bounds(locator: Locator) {
  const box = await locator.boundingBox();
  if (!box) throw new Error("Expected visible chart controls");
  return box;
}

test("drags charts, previews snapped width and height, and remembers the arrangement", async ({
  page,
}, info) => {
  const desktop = info.project.name === "desktop";
  const screenshots = desktop && process.env.OVERVIEW_CUSTOMIZE_SCREENSHOTS;
  await signIn(page, "ada@northwind.example", "/overview?theme=a");
  await page.getByRole("button", { name: "Customize" }).click();
  const grid = page.getByRole("list", { name: "Chart cards" });
  const cards = grid.locator(":scope > li");
  const daily = grid.getByRole("listitem", { name: "Daily spend", exact: true });
  const agents = grid.getByRole("listitem", { name: "Most used agents", exact: true });
  const assistants = grid.getByRole("listitem", { name: "AI assistants", exact: true });
  await expect(daily.getByRole("figure", { name: "Daily spend trend" })).toBeVisible();
  expect((await bounds(daily)).height).toBe((await bounds(agents)).height);
  await grid.evaluate((node) => {
    node.scrollIntoView({ block: "start" });
    node.ownerDocument.defaultView?.scrollBy(0, -155);
  });

  if (desktop) {
    const start = await bounds(assistants.getByRole("button", { name: "Move AI assistants" }));
    const target = await bounds(daily);
    await page.mouse.move(start.x + start.width / 2, start.y + start.height / 2);
    await page.mouse.down();
    await page.mouse.move(target.x + target.width / 2, target.y + 30, { steps: 16 });
    await expect(grid.locator("[data-drop-target]")).toHaveAccessibleName("Daily spend");
    if (screenshots) {
      await page.screenshot({
        path: join(screenshots, "overview-drag.png"),
        animations: "disabled",
      });
    }
    await page.mouse.up();
    await expect(cards.first()).toHaveAccessibleName("AI assistants");

    const resize = daily.getByRole("slider", { name: "Resize Daily spend", exact: true });
    await resize.scrollIntoViewIfNeeded();
    const handle = await bounds(resize);
    const plot = daily.locator("figure svg");
    const initialPlot = await bounds(plot);
    const step = ((await bounds(grid)).width + 12) / 12;
    await page.mouse.move(handle.x + handle.width / 2, handle.y + handle.height / 2);
    await page.mouse.down();
    await page.mouse.move(
      handle.x + handle.width / 2 + step * 4,
      handle.y + handle.height / 2 + 128,
      {
        steps: 16,
      },
    );
    await expect(resize).toHaveAttribute("aria-valuenow", "8");
    await expect(daily.getByText("8 cols × 7 rows")).toBeVisible();
    expect((await bounds(plot)).height).toBeGreaterThan(initialPlot.height);
    if (screenshots) {
      await page.screenshot({
        path: join(screenshots, "overview-resize-taller.png"),
        animations: "disabled",
      });
    }
    await page.mouse.up();
    await expect(resize).toHaveAttribute("aria-valuenow", "8");
    await expect(daily.getByRole("slider", { name: "Resize Daily spend height" })).toHaveAttribute(
      "aria-valuenow",
      "7",
    );
    await resize.focus();
    await page.keyboard.press("End");
    await expect(resize).toHaveAttribute("aria-valuenow", "12");
    expect((await bounds(daily)).width).toBeCloseTo((await bounds(grid)).width, 0);

    await page.setViewportSize({ width: 990, height: 900 });
    await expect(resize).toHaveAttribute("aria-valuemin", "6");
    await resize.press("Home");
    await expect(resize).toHaveAttribute("aria-valuenow", "6");
    await page.setViewportSize({ width: 1440, height: 900 });
    await expect(resize).toHaveAttribute("aria-valuenow", "12");
  } else {
    await expect(
      daily.getByRole("slider", { name: "Resize Daily spend", exact: true }),
    ).toHaveCount(0);
    expect((await bounds(daily)).width).toBeCloseTo((await bounds(grid)).width, 0);
    const start = await bounds(daily.getByRole("button", { name: "Move Daily spend" }));
    const target = await bounds(agents);
    const session = await page.context().newCDPSession(page);
    const touch = { x: start.x + start.width / 2, y: start.y + start.height / 2 };
    await session.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [touch] });
    for (let step = 1; step <= 12; step++) {
      await session.send("Input.dispatchTouchEvent", {
        type: "touchMove",
        touchPoints: [{ x: touch.x, y: touch.y + ((target.y + 45 - touch.y) * step) / 12 }],
      });
    }
    await expect(grid.locator("[data-drop-target]")).toHaveAccessibleName("Most used agents");
    await session.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
    await expect(cards.first()).toHaveAccessibleName("Most used agents");
    await daily.getByRole("slider", { name: "Resize Daily spend height" }).press("ArrowDown");
  }

  await page.getByRole("button", { name: "Done" }).click();
  await expect(page.getByRole("button", { name: "Move Daily spend" })).toHaveCount(0);
  await page.reload();
  await expect(cards.first()).toHaveAccessibleName(desktop ? "AI assistants" : "Most used agents");
  await page.getByRole("button", { name: "Customize" }).click();
  await expect(daily.getByRole("slider", { name: "Resize Daily spend height" })).toHaveAttribute(
    "aria-valuenow",
    desktop ? "7" : "6",
  );
  if (desktop) {
    await expect(
      daily.getByRole("slider", { name: "Resize Daily spend", exact: true }),
    ).toHaveAttribute("aria-valuenow", "12");
  }
  await page.getByRole("button", { name: "Reset layout" }).click();
  await expect(cards.first()).toHaveAccessibleName("Daily spend");
});
