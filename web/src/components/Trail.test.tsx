import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { DrillLink, TrailPage } from "./Trail";

function App() {
  return (
    <Routes>
      <Route path="/trends" element={<TrailPage here="Trends" showCrumbs={false}>
        <DrillLink to="/trends/departments/1">Computer Science</DrillLink></TrailPage>} />
      <Route path="/trends/departments/1" element={<TrailPage here="Computer Science" fallback={[{ label: "Trends", to: "/trends" }]}>
        <DrillLink to="/courses/7">CS 110</DrillLink></TrailPage>} />
      <Route path="/courses/7" element={<TrailPage here="CS 110 Algorithms" fallback={[{ label: "Search", to: "/" }]}>
        <p>course</p></TrailPage>} />
    </Routes>
  );
}

describe("drill-down breadcrumbs", () => {
  it("show the way the user came, each step a link back", async () => {
    render(<MemoryRouter initialEntries={["/trends"]}><App /></MemoryRouter>);
    await userEvent.click(screen.getByRole("link", { name: "Computer Science" }));
    await userEvent.click(screen.getByRole("link", { name: "CS 110" }));
    const crumbs = screen.getByRole("navigation", { name: "Breadcrumb" });
    expect(crumbs).toHaveTextContent("TrendsComputer ScienceCS 110 Algorithms");
    expect(screen.getByRole("link", { name: "Computer Science" })).toHaveAttribute("href", "/trends/departments/1");
    expect(screen.getByText("CS 110 Algorithms")).toHaveAttribute("aria-current", "page");
  });

  it("fall back to the usual way when a page is opened directly", () => {
    render(<MemoryRouter initialEntries={["/courses/7"]}><App /></MemoryRouter>);
    expect(screen.getByRole("navigation", { name: "Breadcrumb" })).toHaveTextContent("SearchCS 110 Algorithms");
  });

  it("mark drill-down links as such", () => {
    render(<MemoryRouter initialEntries={["/trends"]}><App /></MemoryRouter>);
    expect(screen.getByRole("link", { name: "Computer Science" })).toHaveClass("drill");
  });
});
