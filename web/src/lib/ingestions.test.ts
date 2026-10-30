import { describe, expect, it } from "vitest";
import { acceptFor, dataTypeLabel, isActive, uploadProblem } from "./ingestions";

const file = (name: string, bytes: number) => new File([new Uint8Array(bytes)], name);

describe("uploadProblem", () => {
  it("accepts an .xlsx within the limit, whatever the case of the extension", () => {
    expect(uploadProblem(file("Enrollment.XLSX", 10), 25)).toBeNull();
  });

  it("explains what is wrong", () => {
    expect(uploadProblem(null, 25)).toBe("Choose a file.");
    expect(uploadProblem(file("data.csv", 10), 25)).toBe("Choose an Excel workbook (.xlsx).");
    expect(uploadProblem(file("big.xlsx", 2 * 1024 * 1024 + 1), 2)).toBe("The file is larger than 2 MB.");
    expect(uploadProblem(file("empty.xlsx", 0), 25)).toBe("The file is empty.");
  });

  it("allows a CSV for one data type", () => {
    expect(uploadProblem(file("spring.csv", 10), 25, [".xlsx", ".csv"])).toBeNull();
    expect(uploadProblem(file("spring.txt", 10), 25, [".xlsx", ".csv"])).toBe("Choose a .xlsx or .csv file.");
  });
});

describe("upload helpers", () => {
  it("is active only while a file is waiting or loading", () => {
    expect(["queued", "loading"].every((status) => isActive({ status: status as never }))).toBe(true);
    expect(["succeeded", "duplicate", "invalid", "failed"].some((status) => isActive({ status: status as never })))
      .toBe(false);
  });

  it("offers only the formats the data type accepts", () => {
    expect(acceptFor([".xlsx"]).includes(".csv")).toBe(false);
    expect(acceptFor([".xlsx", ".csv"]).includes(".csv")).toBe(true);
  });

  it("names data types", () => {
    expect(dataTypeLabel("workbook")).toBe("Full workbook");
    expect(dataTypeLabel("student_activity")).toBe("Student activity");
    expect(dataTypeLabel("enrollment", [{ key: "enrollment", label: "Enrollments (CSV)" }])).toBe("Enrollments (CSV)");
  });
});
