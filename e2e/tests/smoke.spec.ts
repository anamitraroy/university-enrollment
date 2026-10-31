import { expect, test, type Browser, type BrowserContext, type Page } from "@playwright/test";

/**
 * The demo path, in a real browser, against the real stack:
 * sign-in → search → course → section drill-down (roster) → trends → forecast → publish to SIS →
 * integrations → ops, plus role checks (analyst) and session checks (wrong password, sign-out).
 *
 * Accounts e2e-admin / e2e-analyst are created by `make e2e` with password E2E_PASSWORD.
 */

const PASSWORD = process.env.E2E_PASSWORD ?? "";
const ADMIN = "e2e-admin@example.edu";
const ANALYST = "e2e-analyst@example.edu";

test.beforeAll(() => {
  if (!PASSWORD) throw new Error("E2E_PASSWORD is not set: run the suite with `make e2e`.");
});

async function signIn(page: Page, email: string, password = PASSWORD) {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
}

const nav = (page: Page) => page.getByRole("navigation", { name: "Main" });

// nginx allows a burst of 5 sign-ins per minute per client, so each role signs in once (in a
// throwaway context) and later tests copy its session cookie into their own page's context, which
// keeps Playwright's traces, screenshots and videos for that page.
type Cookies = Awaited<ReturnType<BrowserContext["cookies"]>>;
const sessions = new Map<string, Cookies>();

async function signedIn(browser: Browser, page: Page, email: string): Promise<Page> {
  let cookies = sessions.get(email);
  if (!cookies) {
    const ctx = await browser.newContext();
    try {
      const login = await ctx.newPage();
      await signIn(login, email);
      await expect(nav(login)).toBeVisible();
      cookies = await ctx.cookies();
      sessions.set(email, cookies);
    } finally {
      await ctx.close();
    }
  }
  await page.context().addCookies(cookies);
  await page.goto("/");
  return page;
}

test.describe.serial("Enrollment Insights smoke test", () => {
  let sectionPath = "";

  test("protected pages require sign-in and wrong passwords are refused", async ({ page }) => {
    await page.goto("/trends");
    await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();

    await signIn(page, ADMIN, "definitely-not-the-password");
    await expect(page.getByRole("alert")).toContainText("incorrect");
    await expect(nav(page)).toHaveCount(0);
  });

  test("admin searches, opens a course and drills into a section", async ({ browser, page }) => {
    await signedIn(browser, page, ADMIN);
    await expect(nav(page).getByRole("link", { name: "Users" })).toBeVisible();

    const search = page.getByLabel("Search courses and programs");
    await search.fill("data scince"); // typo on purpose: search is fuzzy
    await expect(page.getByRole("link", { name: /BS Data Science/ })).toBeVisible();

    await search.fill("CS 110");
    await page.getByRole("link", { name: /CS 110.*Algorithms/ }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Algorithms" })).toBeVisible();
    await expect(page.getByRole("figure", { name: "Enrollment by term" })).toBeVisible();

    const firstSection = page.locator('a[href^="/sections/"]').first();
    sectionPath = (await firstSection.getAttribute("href")) ?? "";
    await firstSection.click();
    // The way here is shown, each step a link back: Search › CS 110 Algorithms › Section …
    const crumbs = page.getByRole("navigation", { name: "Breadcrumb" });
    await expect(crumbs.getByRole("link", { name: "Search" })).toBeVisible();
    await expect(crumbs.getByRole("link", { name: /CS 110 Algorithms/ })).toBeVisible();
    const roster = page.getByRole("region", { name: "Students", exact: true });
    await expect(roster).toBeVisible();
    // Admins see real student emails, and the view is audited.
    await expect(roster.getByText(/^[^•]+@student\.example\.edu$/).first()).toBeVisible();
    await expect(roster.getByText(/•••/)).toHaveCount(0);
  });

  test("search shows counts; a program lists its courses, which drill into the course", async ({ browser, page }) => {
    await signedIn(browser, page, ADMIN);
    await expect(page.getByText(/^The catalog has \d+ courses and \d+ programs\.$/)).toBeVisible();
    await expect(page.getByRole("button", { name: /^Programs \d+$/ })).toBeVisible();

    await page.getByLabel("Search courses and programs").fill("BS Computer Science");
    await page.getByRole("link", { name: /BS Computer Science/ }).click();
    await expect(page.getByRole("heading", { level: 1, name: "BS Computer Science" })).toBeVisible();
    const own = page.getByRole("table", { name: "Computer Science courses" });
    await expect(own).toBeVisible();
    await own.getByRole("link", { name: /CS 110.*Algorithms/ }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Algorithms" })).toBeVisible();
    const crumbs = page.getByRole("navigation", { name: "Breadcrumb" });
    await expect(crumbs.getByRole("link", { name: "BS Computer Science" })).toBeVisible();
  });

  test("trends and ops pages render", async ({ browser, page }) => {
    await signedIn(browser, page, ADMIN);
    await nav(page).getByRole("link", { name: "Trends" }).click();
    await expect(page.getByRole("heading", { name: "Enrollment trends" })).toBeVisible();
    await expect(page.getByRole("figure", { name: "Institution-wide enrollment" })).toBeVisible();

    await nav(page).getByRole("link", { name: "Operations" }).click();
    await expect(page.getByRole("heading", { name: "Operations" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Data-quality rules" })).toBeVisible();
    await expect(page.getByText("SECTION_OVER_CAPACITY")).toBeVisible();
  });

  test("admin runs a forecast and publishes it to the SIS", async ({ browser, page }) => {
    await signedIn(browser, page, ADMIN);
    await nav(page).getByRole("link", { name: "Forecast" }).click();
    await expect(page.getByRole("heading", { name: "How the model was chosen" })).toBeVisible();
    await expect(page.getByText("Selected", { exact: true })).toBeVisible();

    // A fresh run, so there is always something unpublished to publish.
    await Promise.all([
      page.waitForResponse((r) => r.url().endsWith("/api/v1/forecasts") && r.request().method() === "POST"
        && r.status() === 201),
      page.getByRole("button", { name: "Run new forecast" }).click(),
    ]);

    const publish = page.getByRole("region", { name: "Publish to the SIS", exact: true });
    await publish.getByRole("button", { name: "Publish to SIS" }).click();
    // The worker delivers in the background; the panel polls until the SIS confirms.
    await expect(publish.locator(".badge", { hasText: "Delivered" })).toBeVisible({ timeout: 90_000 });
    await expect(publish.getByText(/SIS-CP-[A-F0-9]{10}/)).toBeVisible();

    await publish.getByRole("link", { name: "View attempts" }).click();
    await expect(page.getByRole("heading", { name: /Attempt log/ })).toBeVisible();
    await expect(page.locator(".badge", { hasText: "Success" }).first()).toBeVisible();
  });

  test("analyst sees masked student data and cannot publish or manage users", async ({ browser, page }) => {
    await signedIn(browser, page, ANALYST);
    await expect(nav(page)).toBeVisible();
    await expect(nav(page).getByRole("link", { name: "Users" })).toHaveCount(0);

    expect(sectionPath, "previous test recorded a section").not.toBe("");
    await page.goto(sectionPath);
    const roster = page.getByRole("region", { name: "Students", exact: true });
    await expect(roster.getByText(/^.•••@student\.example\.edu$/).first()).toBeVisible();
    await expect(roster.getByText(/masked for analysts/)).toBeVisible();

    await nav(page).getByRole("link", { name: "Forecast" }).click();
    await expect(page.getByRole("heading", { name: "How the model was chosen" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Publish to SIS" })).toHaveCount(0);

    await page.goto("/admin/users");
    await expect(page.getByText("Only administrators can manage users.")).toBeVisible();
  });

  test("signing out ends the session", async ({ browser, page }) => {
    await signedIn(browser, page, ANALYST); // last test: revoking this session is fine
    await expect(nav(page)).toBeVisible();
    await page.getByRole("button", { name: "Sign out" }).click();
    await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
    await page.goto("/forecast");
    await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  });
});
