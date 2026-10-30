import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { DeliveryBadge, ResultBadge, RiskBadge, riskLabel } from "./Badges";

describe("badges", () => {
  it.each([
    ["pending", "Queued"],
    ["in_flight", "Sending"],
    ["delivered", "Delivered"],
    ["failed", "Failed"],
  ] as const)("delivery status %s reads %s", (status, label) => {
    render(<DeliveryBadge status={status} />);
    expect(screen.getByText(label)).toBeInTheDocument();
  });

  it("keeps icons out of the accessible name", () => {
    render(<DeliveryBadge status="delivered" />);
    expect(screen.getByText("✓")).toHaveAttribute("aria-hidden", "true");
  });

  it("explains forecast risk in a tooltip", () => {
    render(<RiskBadge flag="over_capacity" />);
    expect(screen.getByText("Over capacity").closest("span[title]"))
      .toHaveAttribute("title", "The upper end of the forecast range exceeds scheduled seats");
    expect(riskLabel("under_utilized")).toBe("Under-utilized");
  });

  it("shows unknown attempt results as they are", () => {
    render(<ResultBadge result="TIMEOUT" />);
    expect(screen.getByText("TIMEOUT")).toHaveClass("badge");
  });
});
