import { NavLink, Route, Routes } from "react-router-dom";
import { CoursePage } from "./pages/CoursePage";
import { ForecastPage } from "./pages/ForecastPage";
import { IntegrationsPage } from "./pages/IntegrationsPage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { ProgramPage } from "./pages/ProgramPage";
import { SearchPage } from "./pages/SearchPage";
import { SectionPage } from "./pages/SectionPage";
import { TrendsPage } from "./pages/TrendsPage";

export function App() {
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
          <NavLink to="/integrations">Integrations</NavLink>
        </nav>
      </header>
      <main>
        <Routes>
          <Route path="/" element={<SearchPage />} />
          <Route path="/courses/:id" element={<CoursePage />} />
          <Route path="/programs/:id" element={<ProgramPage />} />
          <Route path="/sections/:id" element={<SectionPage />} />
          <Route path="/trends" element={<TrendsPage />} />
          <Route path="/forecast" element={<ForecastPage />} />
          <Route path="/integrations" element={<IntegrationsPage />} />
          <Route path="*" element={<NotFoundPage />} />
        </Routes>
      </main>
    </>
  );
}
