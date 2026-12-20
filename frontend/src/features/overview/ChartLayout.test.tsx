import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it } from "vitest";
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

afterEach(() => localStorage.clear());

it("reorders and resizes cards, saves the row layout, and restores defaults on reset", async () => {
  const user = userEvent.setup();
  const { unmount } = render(<ChartLayout storageKey={storageKey} charts={charts} />);
  const cards = () =>
    within(screen.getByRole("list", { name: "Chart cards" })).getAllByRole("listitem");
  await user.click(screen.getByRole("button", { name: "Customize" }));
  screen.getByRole("button", { name: "Move Most used agents earlier" }).focus();
  await user.keyboard("{Enter}");
  expect(cards()[0]).toHaveAccessibleName("Most used agents");
  expect(screen.getByRole("status")).toHaveTextContent("moved to position 1 of 6");
  await user.selectOptions(screen.getByRole("combobox", { name: "Daily spend size" }), "wide");
  expect(cards()[1]).toHaveClass("lg:col-span-8");
  await user.selectOptions(screen.getByRole("combobox", { name: "Layout" }), "row");
  expect(screen.getByRole("combobox", { name: "Daily spend size" })).toBeDisabled();
  unmount();
  render(<ChartLayout storageKey={storageKey} charts={charts} />);
  expect(cards()[0]).toHaveAccessibleName("Most used agents");
  await user.click(screen.getByRole("button", { name: "Customize" }));
  expect(screen.getByRole("combobox", { name: "Layout" })).toHaveValue("row");
  expect(screen.getByRole("combobox", { name: "Daily spend size" })).toHaveValue("wide");
  await user.click(screen.getByRole("button", { name: "Reset layout" }));
  expect(cards()[0]).toHaveAccessibleName("Daily spend");
  expect(screen.getByRole("combobox", { name: "Layout" })).toHaveValue("grid");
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
