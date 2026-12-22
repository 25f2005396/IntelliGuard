import { expect, test } from "@playwright/test";
import { addVideoCamera, footage, signIn } from "./helpers";

test.beforeEach(({ page }) => signIn(page));

test("activities are reported, and similar people at linked cameras are suggested", async ({ page }) => {
  test.setTimeout(150_000); // Loading the models takes about 20 seconds.
  await addVideoCamera(page, "Hall", "street.avi");
  await addVideoCamera(page, "Yard", "street.avi");

  await page.goto("/movements");
  await expect(page.getByText("No movements yet")).toBeVisible();
  await page.getByRole("button", { name: "Link cameras" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("From").selectOption("Hall");
  await dialog.getByLabel("To", { exact: true }).selectOption("Hall");
  await expect(dialog.getByText("Choose two different cameras.")).toBeVisible();
  await dialog.getByLabel("To", { exact: true }).selectOption("Yard");
  await dialog.getByRole("button", { name: "Save link" }).click();
  await expect(page.getByText("Hall ↔ Yard")).toBeVisible();

  await page.goto("/activities");
  await page.getByRole("button", { name: "Add activity rule" }).click();
  await dialog.getByLabel("Camera").selectOption("Hall");
  await dialog.getByLabel("Activity").selectOption("Unattended item");
  await expect(dialog.getByText("This camera does not detect bags, laptops or phones.")).toBeVisible();
  await expect(dialog.getByRole("button", { name: "Save rule" })).toBeDisabled();
  await dialog.getByLabel("Activity").selectOption("No movement");
  await dialog.getByLabel("Report after no movement for, seconds").fill("1");
  await dialog.getByLabel("Name").fill("Quiet hall");
  await dialog.getByRole("button", { name: "Save rule" }).click();
  await expect(page.getByRole("row", { name: /Quiet hall.*No movement.*after 1 s.*Hall/ })).toBeVisible();

  await page.goto("/cameras");
  await page.getByRole("button", { name: "Start Hall" }).click();
  await page.getByRole("button", { name: "Start Yard" }).click();
  await expect(page.getByText(/^Hall: Person \d+ did not move for/).first()).toBeVisible({ timeout: 90_000 });
  await page.goto("/events");
  await expect(page.getByText(/did not move for/).first()).toBeVisible();

  await page.goto("/movements");
  const picture = page.getByRole("img", { name: /^Person \d+ at Yard$/ }).first();
  await expect(picture).toBeVisible({ timeout: 60_000 });
  await expect.poll(() => picture.evaluate((i: HTMLImageElement) => i.naturalWidth)).toBeGreaterThan(10);
  await page.getByRole("button", { name: /^Confirm person/ }).first().click();
  await page.getByLabel("Filter by review").selectOption("Confirmed");
  await expect(page.getByText("by E2E Root").first()).toBeVisible();
  await page.getByRole("button", { name: "Show possible way" }).first().click();
  await expect(dialog.getByRole("listitem").first()).toBeVisible();
  await dialog.getByRole("button", { name: "Close" }).click();

  await page.goto("/activities");
  await page.getByRole("button", { name: "Remove Quiet hall" }).click();
  await dialog.getByRole("button", { name: "Remove rule" }).click();
  await expect(page.getByText("No activity rules yet")).toBeVisible();
  await page.goto("/cameras");
  await page.getByRole("button", { name: "Stop Hall" }).click();
  await page.getByRole("button", { name: "Stop Yard" }).click();
});

test("a person is enrolled with consent, and removed again", async ({ page }) => {
  await page.goto("/identities");
  await page.getByRole("button", { name: "Enrol a person" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Name").fill("Test Volunteer");
  await dialog.getByLabel("Consent").fill("Signed form in folder 3");
  await dialog.getByRole("button", { name: "Enrol person" }).click();
  await expect(dialog.getByText("Enrol only people who have agreed")).toBeVisible();
  await dialog.getByLabel(/^This person freely agreed/).check();
  await dialog.getByRole("button", { name: "Enrol person" }).click();
  await expect(page.getByRole("row", { name: /Test Volunteer.*Needs a portrait/ })).toBeVisible();
  await page.getByLabel("Portrait of Test Volunteer", { exact: true }).setInputFiles(footage("portrait.jpg"));
  await expect(page.getByRole("row", { name: /Test Volunteer.*Recognised/ })).toBeVisible({ timeout: 20_000 });
  await page.getByRole("button", { name: "Remove Test Volunteer" }).click();
  await dialog.getByRole("button", { name: "Remove person" }).click();
  await expect(page.getByText("Nobody is enrolled")).toBeVisible();
});
