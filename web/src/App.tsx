import { NavLink, Route, Routes } from "react-router-dom";
import { CoursePage } from "./pages/CoursePage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { ProgramPage } from "./pages/ProgramPage";
import { SearchPage } from "./pages/SearchPage";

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
        </nav>
      </header>
      <main>
        <Routes>
          <Route path="/" element={<SearchPage />} />
          <Route path="/courses/:id" element={<CoursePage />} />
          <Route path="/programs/:id" element={<ProgramPage />} />
          <Route path="*" element={<NotFoundPage />} />
        </Routes>
      </main>
    </>
  );
}
