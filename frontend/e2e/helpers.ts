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
