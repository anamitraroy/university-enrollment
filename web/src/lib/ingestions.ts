import type { Ingestion, IngestionStatus, UploadType } from "../api/types";

export const INGESTION_LABEL: Record<IngestionStatus, { label: string; className: string }> = {
  queued: { label: "Waiting", className: "badge accent" },
  loading: { label: "Loading", className: "badge accent" },
  succeeded: { label: "Loaded", className: "badge ok" },
  duplicate: { label: "Already loaded", className: "badge" },
  invalid: { label: "Not a valid workbook", className: "badge crit" },
  failed: { label: "Failed", className: "badge crit" },
};

/** Still in progress: worth polling for. */
export const isActive = (i: Pick<Ingestion, "status">) => i.status === "queued" || i.status === "loading";

/** Client-side check before uploading; the API checks again. Returns a problem, or null. */
export function uploadProblem(file: File | null, maxMb: number, formats: string[] = [".xlsx"]): string | null {
  if (!file) return "Choose a file.";
  const name = file.name.toLowerCase();
  if (!formats.some((ext) => name.endsWith(ext))) {
    return formats.length === 1 && formats[0] === ".xlsx"
      ? "Choose an Excel workbook (.xlsx)."
      : `Choose a ${formats.join(" or ")} file.`;
  }
  if (file.size > maxMb * 1024 * 1024) return `The file is larger than ${maxMb} MB.`;
  if (file.size === 0) return "The file is empty.";
  return null;
}

/** The file picker's accept attribute for a set of extensions. */
const MIME: Record<string, string> = {
  ".csv": "text/csv",
  ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
};
export const acceptFor = (formats: string[]) => formats.map((ext) => `${ext},${MIME[ext] ?? ""}`).join(",");

const LABELS: Record<string, string> = {
  department: "Departments", program: "Programs", term: "Terms", student: "Students", instructor: "Instructors",
  course: "Courses", section: "Course sections", enrollment: "Enrollments", student_activity: "Student activity",
  integration_event: "Integration events",
};

/** What an upload or load contained, in a few words. */
export function dataTypeLabel(key: string, types?: Pick<UploadType, "key" | "label">[]): string {
  if (key === "workbook") return "Full workbook";
  return types?.find((t) => t.key === key)?.label ?? LABELS[key] ?? key.replace(/_/g, " ");
}
