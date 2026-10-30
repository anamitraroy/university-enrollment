import { NavLink, Route, Routes } from "react-router-dom";
import { useAuth } from "./auth/AuthContext";
import { ErrorState, LoadingBlock } from "./components/States";
import { AccountPage } from "./pages/AccountPage";
import { AskPage } from "./pages/AskPage";
import { ChangePasswordPage } from "./pages/ChangePasswordPage";
import { CoursePage } from "./pages/CoursePage";
import { ForecastPage } from "./pages/ForecastPage";
import { IntegrationsPage } from "./pages/IntegrationsPage";
import { LoginPage } from "./pages/LoginPage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { OpsPage } from "./pages/OpsPage";
import { ProgramPage } from "./pages/ProgramPage";
import { SearchPage } from "./pages/SearchPage";
import { SectionPage } from "./pages/SectionPage";
import { DepartmentTrendsPage } from "./pages/DepartmentTrendsPage";
import { TrendsPage } from "./pages/TrendsPage";
import { UsersPage } from "./pages/UsersPage";

export function App() {
  const auth = useAuth();

  if (auth.status === "loading") {
    return <main><LoadingBlock label="Checking your session" rows={2} /></main>;
  }
  if (auth.status === "error") {
    return <main><ErrorState error={auth.error} title="Cannot reach the server" /></main>;
  }
  // Signed out: the sign-in page is shown at whatever URL was requested, which then loads after sign-in.
  if (auth.status === "signed_out" || !auth.user) return <LoginPage />;
  if (auth.user.must_change_password) return <ChangePasswordPage forced />;

  return (
    <>
      <header className="topbar">
        <NavLink to="/" className="brand" aria-label="Enrollment Insights home">
          <span className="brand-mark" aria-hidden="true"><i /><i /><i /></span>
          Enrollment Insights
        </NavLink>
        <nav aria-label="Main">
          <NavLink to="/" end>Search</NavLink>
          <NavLink to="/trends">Trends</NavLink>
          <NavLink to="/forecast">Forecast</NavLink>
          <NavLink to="/ask">Ask</NavLink>
          <NavLink to="/integrations">Integrations</NavLink>
          <NavLink to="/ops">Operations</NavLink>
          {auth.isAdmin && <NavLink to="/admin/users">Users</NavLink>}
        </nav>
        <div className="user-menu">
          <NavLink to="/account" className="user-name" title={auth.user.email}>
            {auth.user.full_name}
            <span className="badge">{auth.isAdmin ? "Admin" : "Analyst"}</span>
          </NavLink>
          <button type="button" className="button secondary small" onClick={() => auth.signOut()}>Sign out</button>
        </div>
      </header>
      <main>
        <Routes>
          <Route path="/" element={<SearchPage />} />
          <Route path="/courses/:id" element={<CoursePage />} />
          <Route path="/programs/:id" element={<ProgramPage />} />
          <Route path="/sections/:id" element={<SectionPage />} />
          <Route path="/trends" element={<TrendsPage />} />
          <Route path="/trends/departments/:id" element={<DepartmentTrendsPage />} />
          <Route path="/forecast" element={<ForecastPage />} />
          <Route path="/ask" element={<AskPage />} />
          <Route path="/integrations" element={<IntegrationsPage />} />
          <Route path="/ops" element={<OpsPage />} />
          <Route path="/account" element={<AccountPage />} />
          <Route path="/admin/users" element={<UsersPage />} />
          <Route path="*" element={<NotFoundPage />} />
        </Routes>
      </main>
    </>
  );
}
