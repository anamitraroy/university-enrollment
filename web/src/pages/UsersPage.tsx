import { Fragment, useEffect, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api } from "../api/client";
import type { AuditEntry, Role, User } from "../api/types";
import { generatePassword, useAuth } from "../auth/AuthContext";
import { EmptyState, ErrorState, LoadingBlock } from "../components/States";

const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString() : "Never");

function problemText(err: unknown): string {
  if (err instanceof ApiError && Array.isArray(err.details)) return `Password ${(err.details as string[]).join("; ")}.`;
  return err instanceof Error ? err.message : "Something went wrong.";
}

export function UsersPage() {
  const { isAdmin } = useAuth();
  useEffect(() => {
    document.title = "Users · Enrollment Insights";
  }, []);
  if (!isAdmin) {
    return <EmptyState>Only administrators can manage users.</EmptyState>;
  }
  return (
    <>
      <header className="entity-head">
        <h1>Users</h1>
        <p className="subtle" style={{ margin: 0 }}>
          Create accounts, change roles, and reset passwords. New and reset accounts get a temporary password that
          must be changed at the next sign-in.
        </p>
      </header>
      <CreateUser />
      <UserList />
      <SecurityLog />
    </>
  );
}

function CreateUser() {
  const queryClient = useQueryClient();
  const [form, setForm] = useState({ full_name: "", email: "", role: "analyst" as Role, password: "" });
  const [created, setCreated] = useState<{ email: string; password: string } | null>(null);
  const create = useMutation({
    mutationFn: () => api.createUser(form),
    onSuccess: (user) => {
      setCreated({ email: user.email, password: form.password });
      setForm({ full_name: "", email: "", role: "analyst", password: "" });
      queryClient.invalidateQueries({ queryKey: ["users"] });
      queryClient.invalidateQueries({ queryKey: ["audit"] });
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    setCreated(null);
    create.mutate();
  };
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });

  return (
    <section className="section card" aria-labelledby="create-h">
      <h2 id="create-h">Add a user</h2>
      <form className="form-grid" onSubmit={submit}>
        <label className="field"><span>Full name</span>
          <input value={form.full_name} onChange={set("full_name")} required autoComplete="off" /></label>
        <label className="field"><span>Email</span>
          <input type="email" value={form.email} onChange={set("email")} required autoComplete="off" /></label>
        <label className="field"><span>Role</span>
          <select value={form.role} onChange={set("role")}>
            <option value="analyst">Analyst: view and forecast; student details masked</option>
            <option value="admin">Admin: everything, including users and publishing</option>
          </select></label>
        <label className="field"><span>Temporary password</span>
          <span className="input-row">
            <input value={form.password} onChange={set("password")} required autoComplete="new-password"
              spellCheck={false} />
            <button type="button" className="button secondary" onClick={() => setForm({ ...form, password: generatePassword() })}>
              Generate
            </button>
          </span></label>
        <div className="form-actions">
          <button type="submit" className="button"
            disabled={create.isPending || !form.full_name || !form.email || !form.password}>
            {create.isPending ? "Creating…" : "Create user"}
          </button>
        </div>
      </form>
      {create.isError && <div className="form-error" role="alert">{problemText(create.error)}</div>}
      {created && (
        <div className="form-success" role="status">
          Created <strong>{created.email}</strong>. Share the temporary password <code>{created.password}</code> with
          them securely; they choose their own at first sign-in. It is not shown again.
        </div>
      )}
    </section>
  );
}

function UserList() {
  const { user: me } = useAuth();
  const queryClient = useQueryClient();
  const users = useQuery({ queryKey: ["users"], queryFn: api.users });
  const [resetFor, setResetFor] = useState<number | null>(null);
  const [resetPassword, setResetPassword] = useState("");
  const [notice, setNotice] = useState<string | null>(null);

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ["users"] });
    queryClient.invalidateQueries({ queryKey: ["audit"] });
  };
  const update = useMutation({
    mutationFn: ({ id, body }: { id: number; body: { role?: Role; is_active?: boolean } }) => api.updateUser(id, body),
    onSuccess: (u) => { setNotice(`Updated ${u.email}.`); refresh(); },
  });
  const reset = useMutation({
    mutationFn: ({ id, password }: { id: number; password: string }) => api.resetPassword(id, password),
    onSuccess: (u) => {
      setNotice(`Temporary password set for ${u.email}: ${resetPassword}. Their sessions were signed out.`);
      setResetFor(null);
      refresh();
    },
  });

  if (users.isPending) return <LoadingBlock label="Loading users" />;
  if (users.isError) return <ErrorState error={users.error} />;

  return (
    <section className="section card" aria-labelledby="users-h">
      <div className="section-head"><h2 id="users-h">Accounts</h2><span className="muted">{users.data.length} users</span></div>
      {(update.isError || reset.isError) && (
        <div className="form-error" role="alert">{problemText(update.error ?? reset.error)}</div>
      )}
      {notice && <div className="form-success" role="status">{notice}</div>}
      <div className="table-wrap">
        <table>
          <thead>
            <tr><th>User</th><th>Role</th><th>Status</th><th>Last sign-in</th><th /></tr>
          </thead>
          <tbody>
            {users.data.map((u: User) => {
              const self = u.user_id === me?.user_id;
              return (
                <Fragment key={u.user_id}>
                  <tr className={u.is_active ? undefined : "dim"}>
                    <td>{u.full_name}{self && <span className="muted"> (you)</span>}<div className="muted">{u.email}</div></td>
                    <td>
                      <select aria-label={`Role for ${u.email}`} value={u.role} disabled={self || update.isPending}
                        onChange={(e) => update.mutate({ id: u.user_id, body: { role: e.target.value as Role } })}>
                        <option value="analyst">Analyst</option>
                        <option value="admin">Admin</option>
                      </select>
                    </td>
                    <td>
                      <span className="chips">
                        {u.is_active ? <span className="badge ok">Active</span> : <span className="badge">Deactivated</span>}
                        {u.is_locked && <span className="badge crit">Locked</span>}
                        {u.must_change_password && <span className="badge warn">Temporary password</span>}
                      </span>
                    </td>
                    <td>{when(u.last_login_at)}</td>
                    <td style={{ display: "flex", gap: 8, justifyContent: "flex-end" }}>
                      <button type="button" className="button secondary small"
                        onClick={() => { setResetFor(resetFor === u.user_id ? null : u.user_id); setResetPassword(generatePassword()); }}>
                        Reset password
                      </button>
                      {!self && (
                        <button type="button" className="button secondary small" disabled={update.isPending}
                          onClick={() => update.mutate({ id: u.user_id, body: { is_active: !u.is_active } })}>
                          {u.is_active ? "Deactivate" : "Activate"}
                        </button>
                      )}
                    </td>
                  </tr>
                  {resetFor === u.user_id && (
                    <tr>
                      <td colSpan={5}>
                        <div className="input-row">
                          <label className="visually-hidden" htmlFor={`reset-${u.user_id}`}>New temporary password</label>
                          <input id={`reset-${u.user_id}`} value={resetPassword} spellCheck={false}
                            onChange={(e) => setResetPassword(e.target.value)} />
                          <button type="button" className="button small" disabled={reset.isPending}
                            onClick={() => reset.mutate({ id: u.user_id, password: resetPassword })}>
                            Set temporary password
                          </button>
                          <button type="button" className="button secondary small" onClick={() => setResetFor(null)}>Cancel</button>
                        </div>
                        <div className="muted" style={{ marginTop: 6 }}>
                          Also unlocks the account. {u.full_name} must choose a new password at next sign-in.
                        </div>
                      </td>
                    </tr>
                  )}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

const ACTION_LABELS: Record<string, string> = {
  "login.succeeded": "Signed in", "login.failed": "Sign-in failed", "logout": "Signed out",
  "account.locked": "Account locked", "password.changed": "Changed password",
  "password.change_failed": "Password change failed", "user.created": "Created user",
  "user.updated": "Updated user", "user.password_reset": "Reset password",
  "pii.roster_viewed": "Viewed student roster",
  "pii.quality_exported": "Exported data-quality records (with student details)",
  "ops.quality_exported": "Exported data-quality records",
  "ingestion.uploaded": "Uploaded data",
};

function SecurityLog() {
  const audit = useQuery({ queryKey: ["audit"], queryFn: () => api.audit(100) });
  return (
    <section className="section card" aria-labelledby="audit-h">
      <div className="section-head"><h2 id="audit-h">Security log</h2><span className="muted">Latest 100 events</span></div>
      {audit.isPending && <LoadingBlock label="Loading security log" />}
      {audit.isError && <ErrorState error={audit.error} />}
      {audit.isSuccess && audit.data.length === 0 && <EmptyState>No events yet.</EmptyState>}
      {audit.isSuccess && audit.data.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead><tr><th>When</th><th>Who</th><th>Event</th><th>Details</th><th>IP</th></tr></thead>
            <tbody>
              {audit.data.map((a: AuditEntry) => (
                <tr key={a.audit_id}>
                  <td>{when(a.at)}</td>
                  <td>{a.email ?? "–"}</td>
                  <td>
                    <span className={a.action.includes("failed") || a.action.includes("locked") ? "badge warn" : "badge"}>
                      {ACTION_LABELS[a.action] ?? a.action}
                    </span>
                  </td>
                  <td className="wrap muted">{describe(a.detail)}</td>
                  <td><code className="muted">{a.ip ?? "–"}</code></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function describe(detail: Record<string, unknown>): string {
  const parts = Object.entries(detail)
    .filter(([k]) => k !== "target_user_id")
    .map(([k, v]) => `${k.replace(/_/g, " ")}: ${typeof v === "object" ? JSON.stringify(v) : String(v)}`);
  return parts.join(" · ") || "–";
}
