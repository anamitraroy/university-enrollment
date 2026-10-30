import { useEffect } from "react";
import { useAuth } from "../auth/AuthContext";
import { ApiKeys } from "../components/ApiKeys";
import { ChangePasswordPage } from "./ChangePasswordPage";

export function AccountPage() {
  const { user } = useAuth();
  useEffect(() => {
    document.title = "Account · Enrollment Insights";
  }, []);
  if (!user) return null;
  return (
    <>
      <header className="entity-head">
        <h1>Your account</h1>
        <div className="chips">
          <span className="badge accent">{user.role === "admin" ? "Administrator" : "Analyst"}</span>
          <span className="badge">{user.email}</span>
        </div>
        <p className="subtle" style={{ margin: 0 }}>
          {user.role === "admin"
            ? "You can publish forecasts to the SIS, manage users and see student names and emails."
            : "You can explore enrollment, trends and forecasts. Student names and emails are masked."}
        </p>
      </header>
      <div className="section" style={{ maxWidth: 480 }}>
        <ChangePasswordPage />
      </div>
      <ApiKeys isAdmin={user.role === "admin"} />
    </>
  );
}
