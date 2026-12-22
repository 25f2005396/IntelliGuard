import { readFile } from "node:fs/promises";
import { expect, test, type Page } from "@playwright/test";
import account from "./account.json";
import { footage } from "./helpers";

async function signIn(page: Page, username = account.username, password = account.password) {
  await page.goto("/login");
  await page.getByLabel("Username or email").fill(username);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
}

/** Adds a user through the interface and returns their one-time link. */
async function addUser(page: Page, username: string, role: string) {
  await page.goto("/users");
  await page.getByRole("button", { name: "Add user" }).click();
  await page.getByLabel("Full name").fill(`Test ${username}`);
  await page.getByLabel("Email").fill(`${username}@example.com`);
  await page.getByLabel("Username").fill(username);
  await page.getByLabel("Role", { exact: true }).selectOption(role);
  await page.getByRole("dialog").getByRole("button", { name: "Add user" }).click();
  return page.getByLabel("One-time link").inputValue();
}

test("signed-out visitors are sent to sign in, and wrong passwords are explained", async ({ page }) => {
  await page.goto("/users");
  await expect(page).toHaveURL("/login");
  await signIn(page, "nobody", "wrong password");
  await expect(page.getByRole("alert").filter({ hasText: "Incorrect username or password" })).toBeVisible();
});

test("the command center shows real readings and survives a reload", async ({ page }) => {
  await signIn(page);
  await expect(page.getByRole("heading", { name: "Command Center" })).toBeVisible();
  await expect(page.getByText(/^(All systems working|1 thing needs attention|\d+ things need attention)$/)).toBeVisible();
  await expect(page.getByRole("meter", { name: "Memory", exact: true })).toHaveAttribute("aria-valuenow", /[1-9]/);
  await expect(page.getByRole("cell", { name: "Signed in" }).first()).toBeVisible();
  await page.reload();
  await expect(page.getByRole("heading", { name: "Command Center" })).toBeVisible();
  const stored = await page.evaluate(() => JSON.stringify([{ ...localStorage }, { ...sessionStorage }, document.cookie]));
  expect(stored).not.toMatch(/ey[A-Za-z0-9]|ig_refresh/);
});

test("a forgotten password is replaced with a link from an email", async ({ page }) => {
  await signIn(page);
  await expect(page.getByRole("heading", { name: "Command Center" })).toBeVisible();
  await addUser(page, "forgetful", "Viewer");
  await page.context().clearCookies();
  await page.goto("/login");
  await page.getByRole("link", { name: "Get a link by email" }).click();
  await expect(page.getByRole("heading", { name: "Forgotten password" })).toBeVisible();
  await page.getByLabel("Username or email").fill("forgetful");
  await page.getByRole("button", { name: "Send link" }).click();
  await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible();
  const mail = () => readFile(footage("mails.txt"), "utf8").catch(() => "");
  await expect.poll(mail).toContain("To: forgetful@example.com");
  await page.goto(/http:\/\/localhost:3100\/set-password#token=\S+/.exec(await mail())![0]);
  await page.getByLabel("New password", { exact: true }).fill("seven quiet lanterns");
  await page.getByLabel("Repeat new password").fill("seven quiet lanterns");
  await page.getByRole("button", { name: "Set password" }).click();
  await expect(page.getByRole("heading", { name: "Password set" })).toBeVisible();
});

test("a new user sets a password, sees only permitted pages and loses access when deactivated", async ({ page, browser }) => {
  await signIn(page);
  await expect(page.getByRole("heading", { name: "Command Center" })).toBeVisible();
  const link = await addUser(page, "e2e-viewer", "Viewer");
  await page.getByRole("button", { name: "Done" }).click();
  await expect(page.getByRole("row", { name: /e2e-viewer/ }).getByText("Password not set")).toBeVisible();

  const context = await browser.newContext();
  const viewer = await context.newPage();
  await viewer.goto(link);
  await viewer.getByLabel("New password", { exact: true }).fill("purple lamp orbit");
  await viewer.getByLabel("Repeat new password").fill("purple lamp orbit");
  await viewer.getByRole("button", { name: "Set password" }).click();
  await viewer.getByRole("link", { name: "Go to sign in" }).click();
  await signIn(viewer, "e2e-viewer", "purple lamp orbit");
  const nav = viewer.getByRole("navigation", { name: "Main" });
  await expect(nav.getByRole("link", { name: "Observability" })).toBeVisible();
  await expect(nav.getByRole("link")).toHaveText(["Command Center", "Live Surveillance", "Digital Twin", "Movement Analytics", "Cameras", "Reports", "Alerts", "Incidents", "Events", "Search", "Incident Investigator", "Event Correlation", "Unusual Movement", "Zones and Boundaries", "Activities", "Schedules", "Observability"]);
  await viewer.goto("/users");
  await expect(viewer.getByRole("alert").filter({ hasText: "Your role does not allow this action." })).toBeVisible();

  await page.getByRole("button", { name: "Actions for Test e2e-viewer" }).click();
  await page.getByRole("menuitem", { name: "Deactivate" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Deactivate" }).click();
  await expect(page.getByText("Deactivated", { exact: true }).last()).toBeVisible();
  await viewer.reload();
  await expect(viewer).toHaveURL("/login");
  await context.close();
});

test("form problems appear next to the field", async ({ page }) => {
  await signIn(page);
  await expect(page.getByRole("heading", { name: "Command Center" })).toBeVisible();
  await page.goto("/users");
  await page.getByRole("button", { name: "Add user" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Add user" }).click();
  await expect(dialog.getByText("Enter a valid email address")).toBeVisible();
  await page.getByLabel("Full name").fill("Copy");
  await page.getByLabel("Email").fill(account.email);
  await page.getByLabel("Username").fill("copycat");
  await page.getByLabel("Role", { exact: true }).selectOption("Viewer");
  await dialog.getByRole("button", { name: "Add user" }).click();
  await expect(dialog.getByText("That email address is already in use.")).toBeVisible();
  await expect(page.getByLabel("Email")).toHaveAttribute("aria-invalid", "true");
});

test("settings and role changes are saved and audited", async ({ page }) => {
  await signIn(page);
  await expect(page.getByRole("heading", { name: "Command Center" })).toBeVisible();
  await page.goto("/settings");
  await page.getByLabel("Organization name").fill("North Campus");
  await page.getByLabel("Timezone").selectOption("Asia/Kolkata");
  await page.getByRole("button", { name: "Save settings" }).click();
  await expect(page.getByRole("banner").getByText("North Campus")).toBeVisible();
  await expect(page.getByRole("banner").getByText("Asia/Kolkata")).toBeVisible();

  await page.goto("/roles");
  const operator = page.getByRole("group", { name: "Security Operator permissions" });
  await operator.getByLabel("View user accounts and roles").check();
  await operator.getByRole("button", { name: "Save permissions" }).click();
  await expect(page.getByText("Security Operator permissions saved")).toBeVisible();
  await page.reload();
  await expect(operator.getByLabel("View user accounts and roles")).toBeChecked();

  await page.goto("/audit");
  await page.getByLabel("Filter by area").selectOption("Settings");
  await expect(page.getByText("timezone: UTC → Asia/Kolkata")).toBeVisible();
});

test("sign-out from the keyboard ends the session", async ({ page }) => {
  await signIn(page);
  await page.getByRole("button", { name: "E2E Root" }).press("Enter");
  await page.getByRole("menuitem", { name: "Sign out" }).press("Enter");
  await expect(page).toHaveURL("/login");
  await page.goto("/");
  await expect(page).toHaveURL("/login");
});

test("on a phone the menu opens and pages do not scroll sideways", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 740 });
  await signIn(page);
  await page.getByRole("button", { name: "Open menu" }).click();
  await page.getByRole("link", { name: "Audit Log", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Audit Log" })).toBeVisible();
  for (const path of ["/", "/users", "/roles", "/settings", "/system", "/audit", "/account"]) {
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    expect(overflow, path).toBeLessThanOrEqual(0);
  }
});

test("clients cannot forge the address in the audit log", async ({ page, request }) => {
  await request.post("/api/v1/auth/login", {
    headers: { "X-Forwarded-For": "203.0.113.9" },
    data: { identifier: "forger", password: "x" },
  });
  await signIn(page);
  await expect(page.getByRole("heading", { name: "Command Center" })).toBeVisible();
  await page.goto("/audit");
  await expect(page.getByRole("cell", { name: "127.0.0.1" }).first()).toBeVisible();
  await expect(page.getByText("203.0.113.9")).toHaveCount(0);
});

test("a lost backend is reported and recovers", async ({ page }) => {
  await signIn(page);
  await expect(page.getByText(/^(All systems working|1 thing needs attention|\d+ things need attention)$/)).toBeVisible();
  await page.route("**/api/**", (route) => route.fulfill({ status: 500, body: "Internal Server Error" }));
  await page.reload();
  await expect(page.getByText("IntelliGuard is not responding")).toBeVisible({ timeout: 15_000 });
  await page.unroute("**/api/**");
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("heading", { name: "Command Center" })).toBeVisible();
});
