import { Link } from "react-router-dom";

export function NotFoundPage() {
  return (
    <div className="state">
      <h1 style={{ marginBottom: 8 }}>Page not found</h1>
      <Link to="/">Go to search</Link>
    </div>
  );
}
