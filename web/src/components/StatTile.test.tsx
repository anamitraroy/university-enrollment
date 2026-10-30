import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { StatTile } from "./StatTile";

describe("StatTile", () => {
  it("shows label, value and sub-text", () => {
    render(<StatTile label="Seats taken" value="1,234" sub="of 1,500" />);
    expect(screen.getByText("Seats taken")).toBeInTheDocument();
    expect(screen.getByText("1,234")).toBeInTheDocument();
    expect(screen.getByText("of 1,500")).toBeInTheDocument();
  });

  it("marks increases and decreases with an arrow, not only color", () => {
    const { rerender } = render(<StatTile label="x" value="1" change={0.12} changeLabel="vs last term" />);
    expect(screen.getByText(/▲ \+12%/)).toHaveClass("delta-up");
    rerender(<StatTile label="x" value="1" change={-0.08} changeLabel="vs last term" />);
    expect(screen.getByText(/▼ −8%/)).toHaveClass("delta-down");
    rerender(<StatTile label="x" value="1" change={0.001} changeLabel="vs last term" />);
    expect(screen.getByText("0%")).not.toHaveClass("delta-up");
  });

  it("leaves out the change line when there is nothing to compare with", () => {
    render(<StatTile label="x" value="1" change={null} changeLabel="vs last term" />);
    expect(screen.queryByText(/vs last term/)).not.toBeInTheDocument();
  });
});
