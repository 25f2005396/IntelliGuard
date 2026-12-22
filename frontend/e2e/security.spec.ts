import { expect, test, type Page } from "@playwright/test";
import { addVideoCamera, signIn } from "./helpers";

test.beforeEach(({ page }) => signIn(page));

const chooseCamera = async (page: Page, name: string) => {
  await page.goto("/zones");
  await page.getByLabel("Camera", { exact: true }).selectOption(name);
};

test("a person in a restricted zone becomes an incident with evidence that is resolved", async ({ page }) => {
  test.setTimeout(150_000); // Loading the model takes about 20 seconds.
  // Records notifications instead of showing them on the desktop of whoever runs the tests.
  await page.addInitScript(() => {
    class Recorder {
      static permission = "granted";
      static requestPermission = async () => "granted";
      constructor(title: string, options: { body: string }) {
        const all = JSON.parse(localStorage.getItem("notified") ?? "[]");
        localStorage.setItem("notified", JSON.stringify([...all, `${title}: ${options.body}`]));
      }
    }
    Object.defineProperty(window, "Notification", { value: Recorder });
  });
  await page.goto("/account");
  await page.getByLabel("Notifications in this browser").check();
  await addVideoCamera(page, "Depot", "street.avi");
  await page.getByRole("button", { name: "Start Depot" }).click();

  await chooseCamera(page, "Depot");
  await page.getByRole("button", { name: "Add zone" }).click();
  const save = page.getByRole("button", { name: "Save zone" });
  await expect(save).toBeDisabled();
  await page.getByRole("button", { name: "Start with a rectangle" }).click();
  // Drag the first corner to the top left, and the third one down to the bottom right.
  const picture = (await page.getByTestId("shapes").boundingBox())!;
  for (const [corner, x, y] of [[1, 0.02, 0.3], [3, 0.98, 0.99]] as const) {
    const handle = (await page.getByRole("button", { name: new RegExp(`^Corner ${corner},`) }).boundingBox())!;
    await page.mouse.move(handle.x + handle.width / 2, handle.y + handle.height / 2);
    await page.mouse.down();
    await page.mouse.move(picture.x + picture.width * x, picture.y + picture.height * y, { steps: 5 });
    await page.mouse.up();
  }
  await expect(page.getByRole("button", { name: "Corner 3, 98% across, 99% down" })).toBeVisible();
  await page.getByLabel("Name").fill("Loading area");
  await page.getByLabel("Severity").selectOption("High");
  await save.click();

  // The alert arrives by itself.
  const toast = page.getByText(/^Depot: Person \d+ .*“Loading area”/).first();
  await expect(toast).toBeVisible({ timeout: 90_000 });
  await expect(page.getByRole("link", { name: /not acknowledged$/ })).toBeVisible();
  const notified = await page.evaluate(() => localStorage.getItem("notified"));
  expect(notified).toMatch(/Restricted zone entry: Loading area, Depot: Person \d+/);
  await page.goto("/live");
  await expect(page.getByRole("link", { name: "High alert" })).toBeVisible();
  await page.goto("/alerts");
  await page.getByRole("link", { name: /“Loading area”/ }).first().click();

  await expect(page.getByRole("heading", { name: "Restricted zone entry: Loading area" })).toBeVisible();
  const evidence = page.getByRole("region", { name: "Evidence", exact: true });
  const picture2 = evidence.getByRole("img", { name: /^Snapshot: Person/ });
  await expect.poll(() => picture2.evaluate((i: HTMLImageElement) => i.naturalWidth), { timeout: 15_000 }).toBeGreaterThan(300);
  await evidence.getByRole("button", { name: /^Clip,/ }).click({ timeout: 30_000 });
  const clip = evidence.locator("video");
  await expect.poll(() => clip.evaluate((v: HTMLVideoElement) => v.duration), { timeout: 15_000 }).toBeGreaterThan(4);
  await clip.evaluate((v: HTMLVideoElement) => v.play());
  await expect.poll(() => clip.evaluate((v: HTMLVideoElement) => v.currentTime)).toBeGreaterThan(0.3);
  const download = page.waitForEvent("download");
  await evidence.getByRole("button", { name: /^Download clip/ }).click();
  expect((await download).suggestedFilename()).toMatch(/^clip-.*\.(mp4|webm)$/);
  const reason = page.getByRole("region", { name: "Why this was reported" });
  await expect(reason.getByText("yolo26s")).toBeVisible();
  await expect(reason.getByRole("listitem").first()).toBeVisible();

  await page.getByRole("button", { name: "Acknowledge", exact: true }).click();
  await expect(page.getByText("New → Acknowledged")).toBeVisible();
  await page.getByRole("button", { name: "Assign to me" }).click();
  await expect(page.getByText("Assigned to E2E Root")).toBeVisible();
  await page.getByLabel("New note").fill("A driver was unloading.");
  await page.getByRole("button", { name: "Add note" }).click();
  await expect(page.getByRole("listitem").filter({ hasText: "A driver was unloading." })).toBeVisible();

  // Switch the zone off first, so that no new incident opens.
  const incident = page.url();
  await chooseCamera(page, "Depot");
  await page.getByRole("button", { name: "Edit Loading area" }).click();
  await page.getByLabel("Switched on").uncheck();
  await save.click();
  await expect(page.getByText("Switched off.")).toBeVisible();
  await page.goto(incident);
  await page.getByRole("button", { name: "Resolve" }).click();
  await page.getByRole("dialog").getByLabel("Note").fill("Permitted delivery.");
  await page.getByRole("button", { name: "Resolve incident" }).click();
  await expect(page.getByRole("button", { name: "Reopen" })).toBeVisible();
  await expect(page.getByText("Permitted delivery.")).toBeVisible();

  await page.goto("/evidence");
  await expect(page.getByRole("img", { name: /“Loading area”/ }).first()).toBeVisible();
  await page.goto("/audit");
  await expect(page.getByText("Downloaded evidence").first()).toBeVisible();
  await expect(page.getByText("Viewed evidence").first()).toBeVisible();
  await page.goto("/cameras");
  await page.getByRole("button", { name: "Stop Depot" }).click();
});

test("schedules and boundaries are set up, with the keyboard too", async ({ page }) => {
  await page.goto("/schedules");
  await page.getByRole("button", { name: "Add schedule" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Name").fill("Closed hours");
  await dialog.getByRole("button", { name: "Add time window" }).click();
  await dialog.getByRole("button", { name: "Add exception" }).click();
  await dialog.getByRole("button", { name: "Save schedule" }).click();
  await expect(dialog.getByText("Choose a date for each exception.")).toBeVisible();
  await dialog.getByLabel("Date", { exact: true }).fill("2026-12-25");
  await dialog.getByRole("button", { name: "Save schedule" }).click();
  await expect(page.getByRole("row", { name: /Closed hours.*Mon to Fri, 18:00 to 08:00.*Sat, Sun, all day/ })).toBeVisible();

  await addVideoCamera(page, "Fence", "small.avi");
  await chooseCamera(page, "Fence");
  await page.getByRole("button", { name: "Add boundary" }).click();
  await page.getByRole("button", { name: "Start with a line" }).click();
  await page.getByRole("button", { name: "End 1, 30% across, 70% down" }).focus();
  await page.keyboard.press("Shift+ArrowLeft");
  await page.keyboard.press("Shift+ArrowUp");
  await expect(page.getByRole("button", { name: "End 1, 25% across, 65% down" })).toBeFocused();
  await page.getByLabel("Report crossings").selectOption("Only where the arrow points");
  await page.getByRole("button", { name: "Turn arrow around" }).click();
  await page.getByLabel("When it applies").selectOption("Closed hours");
  await page.getByRole("button", { name: "Save boundary" }).click();
  await expect(page.getByText("Enter a name")).toBeVisible();
  await page.getByLabel("Name").fill("Perimeter line");
  await page.getByRole("button", { name: "Save boundary" }).click();
  await expect(page.getByText("Boundary, one direction")).toBeVisible();

  await page.goto("/schedules");
  await page.getByRole("button", { name: "Remove Closed hours" }).click();
  await dialog.getByRole("button", { name: "Remove schedule" }).click();
  await expect(page.getByText("Still used by Perimeter line.")).toBeVisible();
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await chooseCamera(page, "Fence");
  await page.getByRole("button", { name: "Remove Perimeter line" }).click();
  await dialog.getByRole("button", { name: "Remove", exact: true }).click();
  await expect(page.getByText("Nothing is watched here yet")).toBeVisible();
});
