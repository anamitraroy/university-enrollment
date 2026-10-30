import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { UploadType } from "../api/types";
import { ExpectedLayout } from "./DataUploads";

const enrollments: UploadType = {
  key: "enrollment", label: "Enrollments", formats: [".xlsx", ".csv"], sheets: ["Enrollments"],
  columns: ["enrollment_id", "student_id"], optional_columns: ["final_grade"],
};

describe("ExpectedLayout", () => {
  it("lists the columns a file of one data type needs", () => {
    render(<ExpectedLayout type={enrollments} />);
    expect(screen.getByText("enrollment_id, student_id")).toBeInTheDocument();
    expect(screen.getByText("final_grade")).toBeInTheDocument();
    expect(screen.getByText(/added or updated by their id/)).toBeInTheDocument();
  });

  it("lists the sheets of a full workbook", () => {
    const workbook: UploadType = { ...enrollments, key: "workbook", formats: [".xlsx"], sheets: ["Terms", "Courses"],
      columns: [], optional_columns: [] };
    render(<ExpectedLayout type={workbook} />);
    expect(screen.getByText(/all ten sheets, laid out like the supplied dataset: Terms, Courses/)).toBeInTheDocument();
  });
});
