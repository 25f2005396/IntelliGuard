import { statSync } from "node:fs";
import path from "node:path";
import { expect, test, type Locator, type Page } from "@playwright/test";
import account from "./account.json";

const footage = (name: string) => path.resolve(__dirname, "../../.cache/e2e", name);

test.beforeEach(async ({ page }) => {
  await page.goto("/login");
  await page.getByLabel("Username or email").fill(account.username);
  await page.getByLabel("Password").fill(account.password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Command Center" })).toBeVisible();
});

async function addVideoCamera(page: Page, name: string, file: string, types: string[] = []) {
  await page.goto("/cameras");
  await page.getByRole("button", { name: "Add camera" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Name", { exact: true }).fill(name);
  await dialog.getByLabel("Source").selectOption("Video file");
  await dialog.getByLabel("Video", { exact: true }).setInputFiles(footage(file));
  await expect(dialog.getByText(`Uploaded ${file}`)).toBeVisible({ timeout: 20_000 });
  for (const type of types) await dialog.getByLabel(type, { exact: true }).check();
  await dialog.getByRole("button", { name: "Test connection" }).click();
  await expect(dialog.getByText("Connection works")).toBeVisible({ timeout: 15_000 });
  await dialog.getByRole("button", { name: "Add camera" }).click();
  await expect(dialog).toBeHidden();
}

/** A fingerprint of the picture that is on screen. */
const pixels = (canvas: Locator) =>
  canvas.evaluate((c: HTMLCanvasElement) => {
    const data = c.getContext("2d")!.getImageData(0, 0, c.width, c.height).data;
    let hash = 0;
    for (let i = 0; i < data.length; i += 64) hash = (hash * 31 + data[i]!) | 0;
    return hash;
  });

async function expectMotion(canvas: Locator) {
  await expect.poll(() => pixels(canvas), { timeout: 15_000 }).not.toBe(0);
  const first = await pixels(canvas);
  await expect.poll(() => pixels(canvas)).not.toBe(first);
}

test("an uploaded video plays on the live wall, expands, and stops", async ({ page }) => {
  // Next.js limits some proxied request bodies to 10 MB, so the file must be larger than that.
  expect(statSync(footage("large.avi")).size).toBeGreaterThan(11 * 1024 * 1024);
  await addVideoCamera(page, "Loading bay", "large.avi");
  await page.getByRole("button", { name: "Start Loading bay" }).click();
  await expect(page.getByRole("row", { name: /Loading bay/ }).getByText("Online")).toBeVisible({ timeout: 15_000 });

  await page.goto("/live");
  const canvas = page.getByRole("img", { name: "Live video from Loading bay" });
  await expectMotion(canvas);
  expect(await canvas.evaluate((c: HTMLCanvasElement) => c.width)).toBeGreaterThan(0);

  await page.getByRole("button", { name: "Expand Loading bay" }).click();
  await expect.poll(() => canvas.evaluate((c: HTMLCanvasElement) => c.width)).toBe(1280);
  await expectMotion(canvas);

  await page.goto("/cameras");
  await page.getByRole("link", { name: "Loading bay" }).click();
  await expectMotion(page.getByRole("img", { name: "Live video from Loading bay" }));
  await page.getByRole("button", { name: "Stop Loading bay" }).click();
  await expect(page.getByText("This camera is off.")).toBeVisible();
  await page.reload();
  await expect(page.getByRole("cell", { name: "Online" })).toBeVisible();
});

test("a wrong address is explained, and passwords are not shown again", async ({ page }) => {
  await page.goto("/cameras");
  await page.getByRole("button", { name: "Add camera" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Name", { exact: true }).fill("Perimeter");
  await dialog.getByLabel("Source").selectOption("Network camera (RTSP or HTTP)");
  await dialog.getByRole("button", { name: "Add camera" }).click();
  await expect(dialog.getByText("Enter an address such as")).toBeVisible();
  await dialog.getByLabel("Address").fill("rtsp://127.0.0.1:9/private-path");
  await dialog.getByLabel("Camera username").fill("ops");
  await dialog.getByLabel("Camera password").fill("hidden-word");
  await dialog.getByRole("button", { name: "Test connection" }).click();
  await expect(dialog.getByText("Nothing answered at this address.")).toBeVisible({ timeout: 15_000 });
  await dialog.getByRole("button", { name: "Add camera" }).click();
  await expect(dialog).toBeHidden();

  await page.getByRole("button", { name: "Start Perimeter" }).click();
  await expect(page.getByRole("row", { name: /Perimeter/ }).getByText("Reconnecting")).toBeVisible({ timeout: 15_000 });
  await page.getByRole("button", { name: "Edit Perimeter" }).click();
  await expect(dialog.getByLabel("Source")).toHaveValue("keep");
  const html = await page.content();
  expect(html).toContain("rtsp://127.0.0.1:9");
  expect(html).not.toContain("hidden-word");
  expect(html).not.toContain("private-path");
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await page.getByRole("button", { name: "Remove Perimeter" }).click();
  await dialog.getByRole("button", { name: "Remove camera" }).click();
  await expect(page.getByRole("row", { name: /Perimeter/ })).toHaveCount(0);
});

test("groups can be created and assigned", async ({ page }) => {
  await page.goto("/cameras");
  await page.getByRole("button", { name: "Groups" }).click();
  await page.getByLabel("New group name").fill("Warehouse");
  await page.getByRole("button", { name: "Add group" }).click();
  await expect(page.getByLabel("Name of Warehouse")).toBeVisible();
  await page.getByRole("button", { name: "Close" }).click();
  await addVideoCamera(page, "Aisle", "small.avi");
  await page.getByRole("button", { name: "Edit Aisle" }).click();
  await page.getByRole("dialog").getByLabel("Group").selectOption("Warehouse");
  await page.getByRole("button", { name: "Save changes" }).click();
  await page.getByLabel("Filter by group").selectOption("Warehouse");
  await expect(page.getByRole("row", { name: /Aisle/ }).getByText("Warehouse")).toBeVisible();
});

/** How many pixels of the overlay are drawn on. */
const drawn = (overlay: Locator) =>
  overlay.evaluate((c: HTMLCanvasElement) => c.getContext("2d")!.getImageData(0, 0, c.width, c.height).data.filter((v, i) => i % 4 === 3 && v > 0).length);

test("people are detected, tracked and shown with their history", async ({ page }) => {
  test.setTimeout(120_000); // Loading the model takes about 20 seconds.
  await addVideoCamera(page, "Bus stop", "street.avi", ["bus"]);
  await page.getByRole("button", { name: "Start Bus stop" }).click();
  await page.getByRole("link", { name: "Bus stop" }).click();
  await expect(page.getByText(/^[34] people, 1 bus$|^1 bus, [34] people$/)).toBeVisible({ timeout: 90_000 });
  const overlay = page.getByTestId("overlay");
  expect(await drawn(overlay)).toBeGreaterThan(1000);

  const history = page.getByRole("region", { name: "Tracking history" });
  await expect(history.getByRole("cell", { name: "person 1", exact: true }).first()).toBeVisible({ timeout: 15_000 });
  await history.getByLabel("Filter by type").selectOption("bus");
  await expect(history.getByRole("cell", { name: /^bus / }).first()).toBeVisible();
  await expect(history.getByRole("cell", { name: /^person / })).toHaveCount(0);

  await page.getByRole("button", { name: "Boxes" }).click();
  await expect.poll(() => drawn(overlay)).toBe(0);
  await page.getByRole("button", { name: "Boxes" }).click();
  await expect.poll(() => drawn(overlay)).toBeGreaterThan(1000);

  await page.goto("/system");
  await expect(page.getByText("frames per second").first()).toBeVisible({ timeout: 15_000 });
  await page.goto("/settings");
  await expect(page.getByRole("radio", { name: /yolo26s/ })).toBeChecked();
  await page.goto("/cameras");
  await page.getByRole("button", { name: "Stop Bus stop" }).click();
});
