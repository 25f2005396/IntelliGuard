import path from "node:path";
import { expect, type Page } from "@playwright/test";
import account from "./account.json";

export const footage = (name: string) => path.resolve(__dirname, "../../.cache/e2e", name);

export async function signIn(page: Page) {
  await page.goto("/login");
  await page.getByLabel("Username or email").fill(account.username);
  await page.getByLabel("Password").fill(account.password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Command Center" })).toBeVisible();
}

export async function addVideoCamera(page: Page, name: string, file: string, types: string[] = []) {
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

/** A zone over most of the picture, drawn with the mouse. */
export async function drawLargeZone(page: Page) {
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
}
