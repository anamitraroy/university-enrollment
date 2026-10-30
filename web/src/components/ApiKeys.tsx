import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import type { ApiKeyOut, ApiKeyScope } from "../api/types";
import { EmptyState, ErrorState, LoadingBlock } from "./States";

const day = (iso: string | null) => (iso ? new Date(iso).toLocaleDateString() : "–");
const EXPIRY_CHOICES = [7, 30, 90, 180, 365];

/** Whether a key can still be used, and if not why, in words. */
export function keyStatus(k: Pick<ApiKeyOut, "is_active" | "revoked_at" | "expires_at">): string {
  if (k.revoked_at) return "Revoked";
  if (!k.is_active) return "Expired";
  const days = Math.ceil((new Date(k.expires_at).getTime() - Date.now()) / 86_400_000);
  return days <= 7 ? `Expires in ${days} day${days === 1 ? "" : "s"}` : "Active";
}

/** Create, list and revoke your own API keys. Admins can also see and revoke everyone's. */
export function ApiKeys({ isAdmin }: { isAdmin: boolean }) {
  const queryClient = useQueryClient();
  const [everyone, setEveryone] = useState(false);
  const [form, setForm] = useState({ name: "", scope: "read" as ApiKeyScope, expires_in_days: 90 });
  const [created, setCreated] = useState<{ key: string; name: string } | null>(null);
  const [copied, setCopied] = useState(false);

  const keys = useQuery({ queryKey: ["api-keys", everyone], queryFn: () => api.apiKeys(everyone) });
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ["api-keys"] });
  const create = useMutation({
    mutationFn: () => api.createApiKey(form),
    onSuccess: (res) => {
      setCreated({ key: res.key, name: res.api_key.name });
      setCopied(false);
      setForm({ name: "", scope: "read", expires_in_days: 90 });
      refresh();
    },
  });
  const revoke = useMutation({ mutationFn: (id: number) => api.revokeApiKey(id), onSuccess: refresh });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    setCreated(null);
    create.mutate();
  };
  const copy = async () => {
    if (!created) return;
    try {
      await navigator.clipboard.writeText(created.key);
      setCopied(true);
    } catch {
      setCopied(false);   // clipboard needs HTTPS or localhost; the key stays selectable on screen
    }
  };

  return (
    <section className="section card" aria-labelledby="keys-h">
      <div className="section-head">
        <h2 id="keys-h">API keys</h2>
        {isAdmin && (
          <label className="muted" style={{ display: "flex", gap: 6, alignItems: "center" }}>
            <input type="checkbox" checked={everyone} onChange={(e) => setEveryone(e.target.checked)} />
            All users&apos; keys
          </label>
        )}
      </div>
      <p className="muted" style={{ marginTop: 0 }}>
        For scripts, notebooks and BI tools: send a key as <code>Authorization: Bearer &lt;key&gt;</code> to any
        <code> /api/v1</code> endpoint (see <a href="/api/docs" target="_blank" rel="noreferrer">the API reference</a>).
        A key acts as you, with your role; <strong>read</strong> keys can only read. Keys can&apos;t manage keys,
        users or the security log.
      </p>

      <form className="form-grid" onSubmit={submit}>
        <label className="field"><span>Name</span>
          <input value={form.name} maxLength={80} placeholder="e.g. nightly export" autoComplete="off"
            onChange={(e) => setForm({ ...form, name: e.target.value })} /></label>
        <label className="field"><span>Scope</span>
          <select value={form.scope} onChange={(e) => setForm({ ...form, scope: e.target.value as ApiKeyScope })}>
            <option value="read">Read: GET requests only</option>
            <option value="write">Write: also run forecasts and the actions your role allows</option>
          </select></label>
        <label className="field"><span>Expires after</span>
          <select value={form.expires_in_days}
            onChange={(e) => setForm({ ...form, expires_in_days: Number(e.target.value) })}>
            {EXPIRY_CHOICES.map((d) => <option key={d} value={d}>{d} days</option>)}
          </select></label>
        <div className="form-actions">
          <button type="submit" className="button" disabled={create.isPending || !form.name.trim()}>
            {create.isPending ? "Creating…" : "Create key"}
          </button>
        </div>
      </form>
      {create.isError && <div className="form-error" role="alert">{(create.error as Error).message}</div>}
      {created && (
        <div className="form-success" role="status">
          <p style={{ margin: "0 0 8px" }}>
            Key <strong>{created.name}</strong> created. Copy it now: <strong>it is not shown again</strong>.
          </p>
          <span className="input-row">
            <input readOnly value={created.key} aria-label="New API key" spellCheck={false}
              onFocus={(e) => e.target.select()} style={{ fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace" }} />
            <button type="button" className="button secondary" onClick={() => void copy()}>
              {copied ? "Copied" : "Copy"}
            </button>
          </span>
        </div>
      )}

      {revoke.isError && <ErrorState error={revoke.error} title="Revoke failed" />}
      {keys.isPending && <LoadingBlock label="Loading API keys" />}
      {keys.isError && <ErrorState error={keys.error} />}
      {keys.isSuccess && keys.data.length === 0 && <EmptyState>No API keys yet.</EmptyState>}
      {keys.isSuccess && keys.data.length > 0 && (
        <div className="table-wrap" style={{ marginTop: 12 }}>
          <table>
            <thead>
              <tr><th>Name</th>{everyone && <th>Owner</th>}<th>Key</th><th>Scope</th><th>Created</th>
                <th>Expires</th><th>Last used</th><th>Status</th><th /></tr>
            </thead>
            <tbody>
              {keys.data.map((k) => (
                <tr key={k.api_key_id} className={k.is_active ? undefined : "dim"}>
                  <td>{k.name}</td>
                  {everyone && <td>{k.owner_email}</td>}
                  <td><code>{k.prefix}_…</code></td>
                  <td>{k.scope === "write" ? <span className="badge warn">write</span> : <span className="badge">read</span>}</td>
                  <td>{day(k.created_at)}</td>
                  <td>{day(k.expires_at)}</td>
                  <td>{k.last_used_at ? new Date(k.last_used_at).toLocaleString() : "never"}</td>
                  <td title={k.revoked_reason ?? undefined}>{keyStatus(k)}</td>
                  <td>
                    {k.is_active && (
                      <button type="button" className="button secondary small" disabled={revoke.isPending}
                        onClick={() => revoke.mutate(k.api_key_id)} aria-label={`Revoke ${k.name}`}>Revoke</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
