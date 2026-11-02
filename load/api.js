// Load test of the read path a university user takes, through nginx like a browser:
// search -> course -> history and sections -> section drill-down -> program -> trends -> forecast -> ops.
//
//   make load                      # 20 virtual users for 1 minute (after a 15 s ramp-up)
//   make load VUS=50 DURATION=3m
//
// Signs in ONCE in setup() and shares that session: nginx allows 10 sign-ins a minute per client (bursts of 5), and
// the point is to load the API and database, not the sign-in limiter. Read-only: no forecasts are run,
// nothing is published, and the analyst role means roster views are masked and not audited.
import http from "k6/http";
import { check, fail, group, sleep } from "k6";

const BASE = __ENV.BASE_URL || "http://localhost:8080";
const VUS = Number(__ENV.VUS || 20);
const DURATION = __ENV.DURATION || "1m";
const RAMP = __ENV.RAMP || "15s";
const P95_READ_MS = Number(__ENV.P95_READ_MS || 500);
const P95_SEARCH_MS = Number(__ENV.P95_SEARCH_MS || 800);
const COOKIE = __ENV.SESSION_COOKIE_NAME || "enroll_session";

// One entry per request name: [kind, p95 limit]. Per-name thresholds also make k6 keep per-endpoint stats.
const ENDPOINTS = {
  "auth/me": ["read", P95_READ_MS],
  "search": ["search", P95_SEARCH_MS],
  "course": ["read", P95_READ_MS],
  "course/enrollment": ["read", P95_READ_MS],
  "course/sections": ["read", P95_READ_MS],
  "course/forecast": ["read", P95_READ_MS],
  "section": ["read", P95_READ_MS],
  "section/students": ["read", P95_READ_MS],
  "program": ["read", P95_READ_MS],
  "program/enrollment": ["read", P95_READ_MS],
  "trends/terms": ["read", P95_READ_MS],
  "trends/departments": ["read", P95_READ_MS],
  "forecasts/latest": ["read", P95_READ_MS],
  "ops/summary": ["read", P95_READ_MS * 2],
};

const thresholds = {
  http_req_failed: ["rate<0.01"],
  checks: ["rate>0.99"],
  "http_req_duration{kind:read}": [`p(95)<${P95_READ_MS}`],
  "http_req_duration{kind:search}": [`p(95)<${P95_SEARCH_MS}`],
};
for (const [name, [, p95]] of Object.entries(ENDPOINTS)) {
  thresholds[`http_req_duration{name:${name}}`] = [`p(95)<${p95}`];
  thresholds[`http_reqs{name:${name}}`] = ["count>=0"];   // always true: only makes k6 report the count
}

export const options = {
  scenarios: {
    browse: {
      executor: "ramping-vus",
      startVUs: 0,
      stages: [{ duration: RAMP, target: VUS }, { duration: DURATION, target: VUS }, { duration: "5s", target: 0 }],
      gracefulRampDown: "5s",
    },
  },
  thresholds,
  summaryTrendStats: ["avg", "med", "p(95)", "p(99)", "max"],
  setupTimeout: "60s",
};

const SEARCHES = ["data", "comp sci", "algorithms", "nurs", "biology", "math", "secrity", "business", "eng", "stat"];
const pick = (xs) => xs[Math.floor(Math.random() * xs.length)];

export function setup() {
  const email = __ENV.LOAD_EMAIL;
  const password = __ENV.LOAD_PASSWORD;
  if (!email || !password) fail("LOAD_EMAIL and LOAD_PASSWORD are not set: run the test with `make load`.");
  const login = http.post(`${BASE}/api/v1/auth/login`, JSON.stringify({ email, password }),
    { headers: { "Content-Type": "application/json" }, tags: { name: "auth/login" } });
  if (login.status !== 200) fail(`sign-in failed: HTTP ${login.status} ${login.body}`);
  const session = login.cookies[COOKIE] && login.cookies[COOKIE][0];
  if (!session) fail(`sign-in returned no ${COOKIE} cookie`);
  const headers = { Cookie: `${COOKIE}=${session.value}`, Accept: "application/json" };

  const ids = (q, type) => {
    const r = http.get(`${BASE}/api/v1/search?q=${q}&type=${type}&limit=50`, { headers, tags: { name: "setup" } });
    return r.status === 200 ? r.json("results").map((x) => x.id) : [];
  };
  const courses = ids("", "course");
  const programs = ids("", "program");
  const sections = [];
  for (const c of courses.slice(0, 12)) {
    const r = http.get(`${BASE}/api/v1/courses/${c}/sections`, { headers, tags: { name: "setup" } });
    if (r.status === 200) for (const s of r.json()) sections.push(s.section_id);
  }
  if (!courses.length || !programs.length || !sections.length) fail("the catalog is empty: is the data loaded?");
  return { headers, courses, programs, sections };
}

export default function (data) {
  const get = (name, path) => {
    const res = http.get(`${BASE}/api/v1${path}`, { headers: data.headers, tags: { name, kind: ENDPOINTS[name][0] } });
    check(res, { [`${name} 200`]: (r) => r.status === 200 });
    return res;
  };
  const think = () => sleep(0.3 + Math.random() * 0.7);

  group("search and course", () => {
    get("auth/me", "/auth/me");
    get("search", `/search?q=${encodeURIComponent(pick(SEARCHES))}&type=all&limit=20`);
    think();
    const course = pick(data.courses);
    get("course", `/courses/${course}`);
    get("course/enrollment", `/courses/${course}/enrollment`);
    get("course/sections", `/courses/${course}/sections`);
    get("course/forecast", `/courses/${course}/forecast`);
    think();
  });

  group("section drill-down", () => {
    const section = pick(data.sections);
    get("section", `/sections/${section}`);
    get("section/students", `/sections/${section}/students`);
    think();
  });

  group("program", () => {
    const program = pick(data.programs);
    get("program", `/programs/${program}`);
    get("program/enrollment", `/programs/${program}/enrollment`);
    think();
  });

  group("trends and forecast", () => {
    get("trends/terms", "/trends/terms");
    get("trends/departments", "/trends/departments");
    get("forecasts/latest", "/forecasts/latest");
    if (Math.random() < 0.2) get("ops/summary", "/ops/summary");   // operators look less often
    think();
  });
}

// ---------------------------------------------------------------- summary (no external k6 libraries)

const ms = (v) => (v === undefined ? "–" : `${v.toFixed(0)} ms`);

export function handleSummary(data) {
  const m = data.metrics;
  const reqs = m.http_reqs ? m.http_reqs.values : { count: 0, rate: 0 };
  const failed = m.http_req_failed ? m.http_req_failed.values.rate : 0;
  const lines = [
    "",
    `Load test: ${VUS} virtual users for ${DURATION} against ${BASE}`,
    `  requests ${reqs.count} (${reqs.rate.toFixed(1)}/s), failed ${(failed * 100).toFixed(2)}%`,
    "",
    "  endpoint               count    median      p95      p99      max   limit  ok",
  ];
  for (const [name, [, limit]] of Object.entries(ENDPOINTS)) {
    const metric = m[`http_req_duration{name:${name}}`];
    if (!metric) continue;
    const v = metric.values;
    const ok = metric.thresholds ? Object.values(metric.thresholds).every((t) => t.ok) : true;
    const count = m[`http_reqs{name:${name}}`] ? m[`http_reqs{name:${name}}`].values.count : "";
    lines.push(`  ${name.padEnd(20)} ${String(count).padStart(6)} ${ms(v.med).padStart(9)} ${ms(v["p(95)"]).padStart(8)} `
      + `${ms(v["p(99)"]).padStart(8)} ${ms(v.max).padStart(8)} ${String(limit).padStart(7)}  ${ok ? "✓" : "✗"}`);
  }
  const failedThresholds = Object.entries(m).filter(([, x]) => x.thresholds && Object.values(x.thresholds).some((t) => !t.ok))
    .map(([k]) => k);
  lines.push("", failedThresholds.length ? `  FAILED thresholds: ${failedThresholds.join(", ")}` : "  All thresholds passed.", "");
  return {
    stdout: lines.join("\n"),
    "/results/summary.json": JSON.stringify(data, null, 2),
  };
}
