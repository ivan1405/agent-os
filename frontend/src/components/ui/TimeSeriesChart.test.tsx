import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import { TimeSeriesChart } from "./TimeSeriesChart";

it("renders stacked layers and exposes individual series values as a table", async () => {
  const { container } = render(
    <TimeSeriesChart
      label="Spend by source"
      variant="stacked"
      points={[
        { label: "Apr 1", values: { native: 4, codex: 6 } },
        { label: "Apr 2", values: { native: 8, codex: 3 } },
      ]}
      series={[
        { key: "native", label: "Native", color: "red" },
        { key: "codex", label: "Codex", color: "blue" },
      ]}
      formatValue={(value) => `$${value}`}
    />,
  );
  expect(container.querySelectorAll("svg polygon")).toHaveLength(2);
  await userEvent.click(screen.getByText("View data"));
  const table = screen.getByRole("table");
  expect(within(table).getByRole("columnheader", { name: "Codex" })).toBeInTheDocument();
  const day = within(table).getByRole("row", { name: "Apr 2 $8 $3" });
  expect(within(day).getByRole("cell", { name: "$3" })).toBeInTheDocument();
});
