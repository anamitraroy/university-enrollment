import { createContext, useContext, type ReactNode } from "react";
import { Link, useLocation, type LinkProps } from "react-router-dom";

/** One step of the way the user came: "Trends" → "Computer Science" → "CS 110 Algorithms". */
export interface Crumb {
  label: string;
  to: string;
}

const TrailContext = createContext<Crumb[]>([]);

function cameFrom(state: unknown): Crumb[] | null {
  const trail = (state as { trail?: unknown } | null)?.trail;
  return Array.isArray(trail) && trail.every((c) => typeof c?.label === "string" && typeof c?.to === "string")
    ? (trail as Crumb[]) : null;
}

/**
 * A page in a drill-down. It shows the way the user came here (each step a link back), and drill-down links
 * on the page carry that way one step further. Opened directly (a bookmark, a shared link), it shows
 * `fallback` instead: the usual way to reach it.
 */
export function TrailPage({ here, fallback = [], children, showCrumbs = true }: {
  here: string; fallback?: Crumb[]; children: ReactNode; showCrumbs?: boolean;
}) {
  const location = useLocation();
  const trail = (cameFrom(location.state) ?? fallback).slice(-6);   // long chains keep their last steps
  const self: Crumb = { label: here, to: location.pathname + location.search };
  return (
    <TrailContext.Provider value={[...trail, self]}>
      {showCrumbs && trail.length > 0 && <Breadcrumbs trail={trail} here={here} />}
      {children}
    </TrailContext.Provider>
  );
}

export function Breadcrumbs({ trail, here }: { trail: Crumb[]; here: string }) {
  return (
    <nav className="breadcrumb" aria-label="Breadcrumb">
      <ol>
        {trail.map((c, i) => <li key={`${c.to}-${i}`}><Link to={c.to} state={{ trail: trail.slice(0, i) }}>{c.label}</Link></li>)}
        <li><span aria-current="page">{here}</span></li>
      </ol>
    </nav>
  );
}

/** A link one level deeper (a course, section, program or department): styled as such, and remembered
 * in the breadcrumbs of the page it opens. */
export function DrillLink({ className, ...props }: LinkProps) {
  const trail = useContext(TrailContext);
  return <Link {...props} className={["drill", className].filter(Boolean).join(" ")} state={{ trail }} />;
}
