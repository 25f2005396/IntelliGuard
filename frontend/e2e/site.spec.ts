import { expect, test } from "@playwright/test";
import { addVideoCamera, drawLargeZone, footage, signIn } from "./helpers";

test.beforeEach(({ page }) => signIn(page));

test("a floor plan shows cameras, areas and incidents, and movement is added up", async ({ page }) => {
  test.setTimeout(150_000); // Loading the models takes about 20 seconds.
  await addVideoCamera(page, "Atrium", "street.avi");
  await page.goto("/zones");
  await page.getByLabel("Camera", { exact: true }).selectOption("Atrium");
  await page.getByRole("button", { name: "Add zone" }).click();
  await page.getByLabel("Name").fill("Vault");
  await drawLargeZone(page);
  await page.getByRole("button", { name: "Save zone" }).click();
  await expect(page.getByRole("button", { name: "Edit Vault" })).toBeVisible();

  await page.goto("/cameras");
  await page.getByRole("button", { name: "Start Atrium" }).click();

  await page.goto("/map");
  await page.getByRole("button", { name: "Add floor plan" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Name").fill("Ground floor");
  await dialog.getByLabel("Picture").setInputFiles(footage("small.avi"));
  await dialog.getByRole("button", { name: "Save floor plan" }).click();
  await expect(dialog.getByRole("alert")).toContainText("Use a PNG or JPEG picture");
  await dialog.getByLabel("Picture").setInputFiles(footage("plan.png"));
  await dialog.getByRole("button", { name: "Save floor plan" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByRole("img", { name: "Floor plan Ground floor" })).toBeVisible();

  await page.getByRole("button", { name: "Edit layout" }).click();
  await page.getByLabel("Place a camera").selectOption("Atrium");
  const camera = page.getByRole("button", { name: /^Atrium,/ });
  const map = (await page.getByTestId("map").boundingBox())!;
  await camera.hover();
  await page.mouse.down();
  await page.mouse.move(map.x + map.width * 0.15, map.y + map.height * 0.2, { steps: 5 });
  await page.mouse.up();
  await camera.press("Shift+ArrowRight");
  await page.getByLabel(/^Direction/).fill("45");
  await page.getByRole("button", { name: "Add area" }).click();
  await page.getByLabel("Area name").fill("Vault");
  await page.getByLabel("Kind").selectOption("Restricted");
  await page.getByLabel("Shown by zone").selectOption("Vault, Atrium");
  await page.getByRole("button", { name: "Save layout" }).click();
  await expect(page.getByText(/1 camera, 1 area/)).toBeVisible();

  await page.reload();
  await expect(page.getByRole("button", { name: /^Atrium, Online, 1 open incident/ })).toBeVisible({ timeout: 60_000 });
  await page.getByRole("button", { name: /^Atrium,/ }).click();
  await expect(page.getByRole("region", { name: "Atrium" }).getByRole("link", { name: /Restricted zone entry: Vault/ })).toBeVisible();
  await page.screenshot({ path: "test-results/map.png" });

  await page.goto("/movement");
  await page.getByLabel("Camera", { exact: true }).selectOption("Atrium");
  await expect(async () => {
    await page.reload();
    await page.getByLabel("Camera", { exact: true }).selectOption("Atrium");
    await expect(page.getByTestId("heatmap")).toBeVisible({ timeout: 3000 });
  }).toPass({ timeout: 40_000 });
  await expect(page.getByRole("row", { name: /^Vault/ })).toBeVisible();
  await page.getByRole("button", { name: "Show table" }).first().click();
  await expect(page.getByRole("cell", { name: "No data" }).first()).toBeVisible();
  await page.getByRole("button", { name: "Show chart" }).click();
  await page.waitForTimeout(1500);
  await page.screenshot({ path: "test-results/movement.png", fullPage: true });
  await page.getByLabel("Heatmap").selectOption("Change from before");
  await expect(page.getByText("Nothing to compare with")).toBeVisible();
});
