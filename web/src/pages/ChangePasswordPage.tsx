import { useEffect, useState, type FormEvent } from "react";
import { ApiError, api } from "../api/client";
import { useAuth } from "../auth/AuthContext";

const MIN_LENGTH = 12;

/** Used both for the forced change after a temporary password and from the Account page. */
export function ChangePasswordPage({ forced = false }: { forced?: boolean }) {
  const { user, setMe, signOut } = useAuth();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [errors, setErrors] = useState<string[]>([]);
  const [done, setDone] = useState(false);
  const [pending, setPending] = useState(false);

  useEffect(() => {
    document.title = "Change password · Enrollment Insights";
  }, []);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const local: string[] = [];
    if (next.length < MIN_LENGTH) local.push(`New password must be at least ${MIN_LENGTH} characters.`);
    if (next !== confirm) local.push("The two new passwords do not match.");
    setErrors(local);
    if (local.length) return;
    setPending(true);
    try {
      const me = await api.changePassword(current, next);
      setCurrent(""); setNext(""); setConfirm("");
      setDone(true);
      setMe(me);
    } catch (err) {
      if (err instanceof ApiError && Array.isArray(err.details)) {
        setErrors((err.details as string[]).map((p) => `New password ${p}.`));
      } else {
        setErrors([err instanceof Error ? err.message : "Could not change the password."]);
      }
    } finally {
      setPending(false);
    }
  };

  const form = (
    <form className={forced ? "auth-card" : "card form-card"} onSubmit={submit} noValidate>
      {forced && (
        <>
          <h1>Choose a new password</h1>
          <p className="subtle" style={{ marginTop: 0 }}>
            {user?.full_name}, you signed in with a temporary password. Choose your own to continue.
          </p>
        </>
      )}
      {!forced && <h2>Change password</h2>}
      <label className="field">
        <span>Current password</span>
        <input type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} />
      </label>
      <label className="field">
        <span>New password</span>
        <input type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)}
          aria-describedby="pw-hint" />
        <small id="pw-hint" className="muted">
          At least {MIN_LENGTH} characters. A few unrelated words make a strong, memorable password.
        </small>
      </label>
      <label className="field">
        <span>Confirm new password</span>
        <input type="password" autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} />
      </label>
      {errors.length > 0 && (
        <div className="form-error" role="alert">{errors.map((m) => <div key={m}>{m}</div>)}</div>
      )}
      {done && !forced && <div className="form-success" role="status">Password changed. Your other sessions were signed out.</div>}
      <button type="submit" className={`button${forced ? " block" : ""}`} disabled={pending || !current || !next || !confirm}>
        {pending ? "Saving…" : "Change password"}
      </button>
      {forced && (
        <button type="button" className="button secondary block" onClick={() => signOut()}>Sign out</button>
      )}
    </form>
  );

  return forced ? <div className="auth-screen">{form}</div> : form;
}
