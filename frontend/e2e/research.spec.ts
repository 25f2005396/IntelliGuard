import { expect, test, type Page } from "@playwright/test";
import { signIn } from "./helpers";

test.beforeEach(({ page }) => signIn(page));

async function register(page: Page, folder: string, name: string) {
  await page.getByRole("button", { name: "Register dataset" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Folder").selectOption(folder);
  await dialog.getByLabel("Name").fill(name);
  await dialog.getByRole("button", { name: "Register dataset" }).click();
  await expect(dialog.getByRole("alert")).toContainText("Enter the licence");
  await dialog.getByLabel("Licence").fill("Test only");
  await dialog.getByRole("button", { name: "Register dataset" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByRole("row", { name: new RegExp(`^${name}, version 1.*Ready`) })).toBeVisible({ timeout: 20_000 });
}

async function measure(page: Page, name: string, dataset: string, fill: (dialog: ReturnType<Page["getByRole"]>) => Promise<unknown>) {
  await page.goto("/experiments");
  await page.getByRole("button", { name: "New experiment" }).first().click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Name").fill(name);
  await dialog.getByLabel("Dataset").selectOption({ label: dataset });
  await fill(dialog);
  await dialog.getByRole("button", { name: "Start experiment" }).click();
  await expect(page.getByRole("heading", { name, level: 1 })).toBeVisible();
  await expect(page.getByText("Done", { exact: true })).toBeVisible({ timeout: 60_000 });
}

test("datasets are checked, and experiments measured, repeated, compared and exported", async ({ page }) => {
  test.setTimeout(180_000);
  await page.goto("/datasets");
  await register(page, "simulated-movement (unusual movement)", "Walks");
  await register(page, "photos (detection)", "Photos");
  await expect(page.getByRole("region", { name: "Photos, version 1" }).getByRole("row", { name: "Test 1 1 3" })).toBeVisible();
  await page.screenshot({ path: "test-results/datasets.png", fullPage: true });

  await measure(page, "Neighbours", "Walks, version 1 (unusual movement)", (d) => d.getByLabel("Largest number").fill("600"));
  await expect(page.getByRole("img", { name: /^ROC curve/ })).toBeVisible();
  await page.getByRole("button", { name: "Repeat" }).click();
  await expect(page.getByText("All quality results are exactly the same.")).toBeVisible({ timeout: 60_000 });
  await page.screenshot({ path: "test-results/experiment.png", fullPage: true });
  await measure(page, "Forest", "Walks, version 1 (unusual movement)", async (d) => {
    await d.getByLabel("Largest number").fill("600");
    await d.getByLabel("Approach").selectOption("Isolation forest");
  });
  await measure(page, "Photos small", "Photos, version 1 (detection)", (d) => d.getByLabel("Model").selectOption({ label: "yolo26s (in use)" }));
  await expect(page.getByRole("row", { name: /^bus / })).toBeVisible();

  await page.goto("/lab");
  await page.getByLabel("Data", { exact: true }).selectOption({ label: "Unusual movement: Walks, version 1, test, at most 600" });
  await expect(page.getByRole("row", { name: /Forest/ })).toBeVisible();
  await expect(page.getByRole("row", { name: /Neighbours/ })).toHaveCount(2);
  await expect(page.getByText("Best").first()).toBeVisible();
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export CSV" }).click();
  expect((await download).suggestedFilename()).toBe("experiments.csv");
  await expect(page.getByRole("heading", { name: "What operators say" })).toBeVisible();
  await expect(page.getByRole("row", { name: /yolo26s Detection In use 1/ })).toBeVisible();
  await page.screenshot({ path: "test-results/lab.png", fullPage: true });

  await page.goto("/datasets");
  await page.getByRole("button", { name: "Walks, version 1" }).click();
  await page.getByRole("button", { name: "Remove", exact: true }).click();
  await page.getByRole("button", { name: "Remove dataset" }).click();
  await expect(page.getByText("Experiments used this version")).toBeVisible();
});
