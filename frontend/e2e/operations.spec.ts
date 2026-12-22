import { expect, test } from "@playwright/test";
import { addVideoCamera, drawLargeZone, signIn } from "./helpers";

test.beforeEach(({ page }) => signIn(page));

test("the command center follows live, and a report and the health of the system can be read", async ({ page }) => {
  test.setTimeout(150_000);
  await addVideoCamera(page, "Foyer", "street.avi");
  await page.goto("/zones");
  await page.getByLabel("Camera", { exact: true }).selectOption("Foyer");
  await page.getByRole("button", { name: "Add zone" }).click();
  await page.getByLabel("Name").fill("Counter");
  await drawLargeZone(page);
  await page.getByRole("button", { name: "Save zone" }).click();
  await page.goto("/cameras");
  await page.getByRole("button", { name: "Start Foyer" }).click();

  // Without reloading, only the live connection can bring these.
  await page.getByRole("link", { name: "Command Center" }).click();
  await expect(page.getByRole("region", { name: "Recent events" }).getByText("Restricted zone entry: Counter").first()).toBeVisible({ timeout: 60_000 });
  const figure = (name: string) => page.locator("dl > div").filter({ has: page.getByText(name, { exact: true }) }).locator("dd").first();
  await expect(figure("Events today")).not.toHaveText("0");
  await expect(figure("Active incidents")).not.toHaveText("0");
  await expect(figure("People in view")).toHaveText(/^[1-9]/);
  await expect(page.getByRole("img", { name: /^Events by hour/ })).toBeVisible();
  await page.waitForTimeout(5000);
  await page.screenshot({ path: "test-results/command-center.png", fullPage: true });

  await page.goto("/reports");
  await expect(page.getByRole("region", { name: "By rule" }).getByRole("row", { name: /^Counter/ })).toBeVisible();
  await expect(page.getByRole("region", { name: "Reliability of the cameras" }).getByRole("row", { name: /^Foyer/ })).toBeVisible();
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Events as CSV" }).click();
  expect((await download).suggestedFilename()).toBe("events.csv");
  await page.screenshot({ path: "test-results/reports.png", fullPage: true });
  await page.emulateMedia({ media: "print" });
  await expect(page.getByRole("button", { name: "Events as CSV" })).toBeHidden();
  await expect(page.getByRole("navigation", { name: "Main" })).toBeHidden();
  await page.pdf({ path: "test-results/report.pdf", format: "A4", printBackground: false }).catch(() => undefined); // Only without a window.
  await page.screenshot({ path: "test-results/report-print.png", fullPage: true });
  await page.emulateMedia({ media: "screen" });
  await page.getByLabel("Period").selectOption("Choose dates");
  await page.getByLabel("From").fill("2026-02-02");
  await page.getByLabel("To", { exact: true }).fill("2026-02-01");
  await expect(page.getByText("Choose a start before the end")).toBeVisible();

  await page.goto("/system");
  await expect(page.getByRole("row", { name: /^Events and incidents Running/ })).toBeVisible();
  await expect(page.getByText("Your live connection").locator("xpath=following-sibling::dd[1]")).toHaveText("Connected");
  await expect(page.getByRole("img", { name: /^Processors\. CPU: latest/ })).toBeVisible();
  await expect(page.getByRole("region", { name: "Errors" })).toBeVisible();
  await page.screenshot({ path: "test-results/system.png", fullPage: true });
});
