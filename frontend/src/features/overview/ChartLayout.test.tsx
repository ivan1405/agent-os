import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { ChartLayout } from "./ChartLayout";

const charts = {
  daily: null,
  agents: null,
  assistants: null,
  teams: null,
  agentSpend: null,
  models: null,
};
const storageKey = "test:tenant-a:user-a";

afterEach(() => {
  localStorage.clear();
  vi.restoreAllMocks();
});

it("migrates old widths and order, saves keyboard edits, and resets the layout", async () => {
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue(
    new DOMRect(0, 0, 1100, 500),
  );
  localStorage.setItem(
    storageKey,
    JSON.stringify({
      row: true,
      cards: [
        { id: "models", size: "full" },
        { id: "daily", size: "wide" },
      ],
    }),
  );
  const user = userEvent.setup();
  const { unmount } = render(<ChartLayout storageKey={storageKey} charts={charts} />);
  const cards = () =>
    within(screen.getByRole("list", { name: "Chart cards" })).getAllByRole("listitem", {
      name: /.+/,
    });
  await user.click(screen.getByRole("button", { name: "Customize" }));
  expect(cards()[0]).toHaveAccessibleName("Top models");
  expect(screen.getByRole("slider", { name: /^Resize Top models$/ })).toHaveAttribute(
    "aria-valuenow",
    "12",
  );
  screen.getByRole("button", { name: "Move Daily spend" }).focus();
  await user.keyboard("{ArrowLeft}");
  expect(cards()[0]).toHaveAccessibleName("Daily spend");
  expect(screen.getByText("Daily spend moved to position 1 of 6.")).toBeInTheDocument();
  const slider = () => screen.getByRole("slider", { name: /^Resize Daily spend$/ });
  const height = () => screen.getByRole("slider", { name: "Resize Daily spend height" });
  expect(height()).toHaveAttribute("aria-valuenow", "5");
  expect(slider()).toHaveAttribute("aria-valuenow", "8");
  slider().focus();
  await user.keyboard("{ArrowRight}");
  expect(slider()).toHaveAttribute("aria-valuenow", "9");
  await user.keyboard("{Shift>}{ArrowDown}{/Shift}");
  expect(height()).toHaveAttribute("aria-valuenow", "6");
  expect(slider()).toHaveAttribute("aria-valuenow", "9");
  unmount();
  render(<ChartLayout storageKey={storageKey} charts={charts} />);
  expect(cards()[0]).toHaveAccessibleName("Daily spend");
  await user.click(screen.getByRole("button", { name: "Customize" }));
  expect(slider()).toHaveAttribute("aria-valuenow", "9");
  expect(height()).toHaveAttribute("aria-valuenow", "6");
  await user.click(screen.getByRole("button", { name: "Reset layout" }));
  expect(cards()[0]).toHaveAccessibleName("Daily spend");
  expect(slider()).toHaveAttribute("aria-valuenow", "4");
  expect(height()).toHaveAttribute("aria-valuenow", "5");
  expect(localStorage.getItem(storageKey)).toBeNull();
});

it("uses the default layout for another account or invalid saved preferences", () => {
  localStorage.setItem(
    storageKey,
    JSON.stringify({ row: true, cards: [{ id: "models", size: "full" }] }),
  );
  const otherKey = "test:tenant-a:user-b";
  localStorage.setItem(otherKey, "{");
  render(<ChartLayout storageKey={otherKey} charts={charts} />);
  expect(
    within(screen.getByRole("list", { name: "Chart cards" })).getAllByRole("listitem")[0],
  ).toHaveAccessibleName("Daily spend");
});
