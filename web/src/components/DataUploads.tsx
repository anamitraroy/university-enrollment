import { useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import type { DataType, UploadType } from "../api/types";
import { INGESTION_LABEL, acceptFor, dataTypeLabel, isActive, uploadProblem } from "../lib/ingestions";
import { useFeatures } from "../lib/useFeatures";
import { EmptyState, ErrorState, LoadingBlock } from "./States";

const time = (iso: string | null) => (iso ? new Date(iso).toLocaleString() : "–");
const size = (n: number | null) => (n == null ? "–" : n > 1_048_576 ? `${(n / 1_048_576).toFixed(1)} MB` : `${Math.round(n / 1024)} KB`);

/** What the chosen data type must contain, so a file can be prepared before it is uploaded. */
export function ExpectedLayout({ type }: { type: UploadType }) {
  if (type.key === "workbook") {
    return (
      <p className="muted" style={{ margin: "0 0 12px" }}>
        An .xlsx with all ten sheets, laid out like the supplied dataset: {type.sheets.join(", ")}. Sheet and
        column names may differ in case, spaces and underscores. Loading it replaces nothing that is missing
        from it: rows absent from the file are reported, not deleted.
      </p>
    );
  }
  return (
    <p className="muted" style={{ margin: "0 0 12px" }}>
      A .csv, or an .xlsx whose only sheet (or the one named <code>{type.sheets[0]}</code>) holds the rows. Columns:{" "}
      <code>{type.columns.join(", ")}</code>
      {type.optional_columns.length > 0 && <> (optional: <code>{type.optional_columns.join(", ")}</code>)</>}.
      Rows are added or updated by their id; other rows and other data stay as they are. Each row is checked
      against the data already stored (for example, that its student and section exist).
    </p>
  );
}

/** Upload a full workbook or one data type to the landing zone (admins), and follow each file to its load. */
export function DataUploads({ isAdmin }: { isAdmin: boolean }) {
  const queryClient = useQueryClient();
  const features = useFeatures();
  const input = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [dataType, setDataType] = useState<DataType>("workbook");
  const [problem, setProblem] = useState<string | null>(null);
  const types = useQuery({
    queryKey: ["upload-types"],
    queryFn: () => api.uploadTypes(),
    enabled: features.data?.landing_zone ?? false,
    staleTime: Infinity,
  });
  const list = useQuery({
    queryKey: ["ingestions"],
    queryFn: () => api.ingestions(20),
    enabled: features.data?.landing_zone ?? false,
    refetchInterval: (q) => ((q.state.data ?? []).some(isActive) ? 2000 : 15000),
  });
  const upload = useMutation({
    mutationFn: (f: File) => api.uploadFile(f, dataType),
    onSuccess: () => {
      setFile(null);
      if (input.current) input.current.value = "";
      void queryClient.invalidateQueries({ queryKey: ["ingestions"] });
    },
  });

  if (features.isPending) return null;
  const maxMb = features.data?.max_upload_mb ?? 25;
  const selected = types.data?.find((t) => t.key === dataType);
  const formats = selected?.formats ?? [".xlsx"];
  const choose = (key: DataType) => {
    setDataType(key);
    setProblem(null);
  };
  const submit = () => {
    const p = uploadProblem(file, maxMb, formats);
    setProblem(p);
    if (!p && file) upload.mutate(file);
  };

  return (
    <section className="section card" aria-labelledby="uploads-h">
      <div className="section-head">
        <h2 id="uploads-h">Data uploads</h2>
        <span className="muted">Landing zone: Azure Blob Storage</span>
      </div>
      {!features.data?.landing_zone ? (
        <p className="muted" style={{ margin: 0 }}>The landing zone is not configured on this deployment.</p>
      ) : (
        <>
          <p className="muted" style={{ marginTop: 0 }}>
            Files placed in the landing zone are validated and loaded automatically, in the order they arrive, with
            the same checks as the initial load; a new forecast follows when anything changed. Each load is a new
            version, listed under <em>Recent loads</em>. A file identical to the latest load is recognized and
            skipped; uploading an earlier version again restores it.
          </p>
          {isAdmin && (
            <>
              <div className="input-row" style={{ marginBottom: 8, maxWidth: 760, flexWrap: "wrap" }}>
                <label className="visually-hidden" htmlFor="upload-type">Data in the file</label>
                <select id="upload-type" value={dataType} onChange={(e) => choose(e.target.value as DataType)}
                  disabled={!types.isSuccess}>
                  {(types.data ?? [{ key: "workbook", label: "Full workbook (all ten sheets)" } as UploadType]).map((t) => (
                    <option key={t.key} value={t.key}>{t.label}</option>
                  ))}
                </select>
                <input ref={input} type="file" accept={acceptFor(formats)} aria-label="File to upload"
                  onChange={(e) => { setFile(e.target.files?.[0] ?? null); setProblem(null); }} />
                <button type="button" className="button" disabled={!file || upload.isPending} onClick={submit}>
                  {upload.isPending ? "Uploading…" : "Upload"}
                </button>
              </div>
              {selected && <ExpectedLayout type={selected} />}
            </>
          )}
          {problem && <div className="form-error" role="alert">{problem}</div>}
          {upload.isError && <ErrorState error={upload.error} title="Upload failed" />}
          {list.isPending && <LoadingBlock label="Loading uploads" />}
          {list.isError && <ErrorState error={list.error} />}
          {list.isSuccess && list.data.length === 0 && <EmptyState>No files have arrived in the landing zone yet.</EmptyState>}
          {list.isSuccess && list.data.length > 0 && (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr><th>Received</th><th>File</th><th>Data</th><th>Size</th><th>From</th><th>Status</th><th>Load</th>
                    <th>Forecast</th><th>Details</th></tr>
                </thead>
                <tbody>
                  {list.data.map((i) => {
                    const s = INGESTION_LABEL[i.status];
                    return (
                      <tr key={i.ingestion_id}>
                        <td>{time(i.received_at)}</td>
                        <td>{i.original_name ?? i.blob_name}</td>
                        <td>{dataTypeLabel(i.data_type, types.data)}</td>
                        <td>{size(i.size_bytes)}</td>
                        <td>{i.trigger === "upload" ? i.uploaded_by_email ?? "upload" : i.trigger === "event" ? "storage event" : "found by scan"}</td>
                        <td><span className={s.className}>{s.label}</span></td>
                        <td className="num">{i.load_batch_id ?? "–"}</td>
                        <td className="num">{i.forecast_run_id ?? "–"}</td>
                        <td className="wrap muted">{i.error ?? (i.finished_at ? `finished ${time(i.finished_at)}` : "")}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </section>
  );
}
