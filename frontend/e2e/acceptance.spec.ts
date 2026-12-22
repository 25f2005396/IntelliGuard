import { expect, test } from "@playwright/test";
import { signIn } from "./helpers";

/** The complete workflow of the specification, section 21, in its order. Pictures of each stage go to test-results/acceptance. */
test("acceptance: from a network camera to an investigated, resolved and evaluated incident", async ({ page }) => {
  test.setTimeout(240_000);
  let shot = 0;
  const picture = (name: string) => page.screenshot({ path: `test-results/acceptance/${String(++shot).padStart(2, "0")}-${name}.png`, fullPage: true });
  const dialog = page.getByRole("dialog");

  await test.step("1. An administrator signs in", () => signIn(page));

  await test.step("2 and 3. A network camera with a password is registered and connected", async () => {
    await page.goto("/cameras");
    await page.getByRole("button", { name: "Add camera" }).click();
    await dialog.getByLabel("Name", { exact: true }).fill("North gate");
    await dialog.getByLabel("Source").selectOption("Network camera (RTSP or HTTP)");
    await dialog.getByLabel("Address").fill("http://127.0.0.1:8101/video");
    await dialog.getByLabel("Camera username").fill("viewer");
    await dialog.getByLabel("Camera password").fill("e2e-camera");
    await dialog.getByRole("button", { name: "Test connection" }).click();
    await expect(dialog.getByText("Connection works")).toBeVisible({ timeout: 20_000 });
    await dialog.getByRole("button", { name: "Add camera" }).click();
    await expect(dialog).toBeHidden();
    await page.getByRole("button", { name: "Start North gate" }).click();
    await expect(page.getByRole("row", { name: /North gate/ }).getByText("Online")).toBeVisible({ timeout: 20_000 });
  });

  await test.step("4. The live dashboard shows it", async () => {
    await page.goto("/live");
    await expect(page.getByRole("figure").filter({ hasText: "North gate" }).getByRole("img", { name: "Live video from North gate" })).toBeVisible();
  });

  await test.step("5 and 6. YOLO finds several people, and ByteTrack gives them numbers", async () => {
    await page.goto("/cameras");
    await page.getByRole("link", { name: "North gate" }).click();
    await expect(page.getByText(/^[2-9] people/)).toBeVisible({ timeout: 90_000 });
    const history = page.getByRole("region", { name: "Tracking history" });
    await expect(history.getByRole("cell", { name: /^person \d+$/ }).nth(1)).toBeVisible({ timeout: 20_000 });
    await picture("tracking");
  });

  await test.step("7. The administrator draws a restricted polygon", async () => {
    await page.goto("/zones");
    await page.getByLabel("Camera", { exact: true }).selectOption("North gate");
    await page.getByRole("button", { name: "Add zone" }).click();
    await page.getByLabel("Name").fill("Turnstile");
    await page.getByLabel("Severity").selectOption("High");
    const area = (await page.getByTestId("shapes").boundingBox())!;
    for (const [x, y] of [[0.02, 0.6], [0.3, 0.6], [0.3, 0.98], [0.02, 0.98]] as const)
      await page.mouse.click(area.x + area.width * x, area.y + area.height * y);
    await expect(page.getByRole("button", { name: /^Corner 4,/ })).toBeVisible();
    await picture("polygon");
    await page.getByRole("button", { name: "Save zone" }).click();
  });

  await test.step("8 to 15. A person goes in, and the alert arrives by itself", async () => {
    const toast = page.getByText(/^North gate: Person \d+ .* the restricted zone “Turnstile”/).first();
    await expect(toast).toBeVisible({ timeout: 60_000 });
    await picture("notification");
  });

  await test.step("16 and 17. The operator opens the incident with its evidence and timeline", async () => {
    await page.goto("/incidents");
    await page.getByLabel("Search").fill("Turnstile");
    await page.getByRole("link", { name: "Restricted zone entry: Turnstile" }).first().click();
    // The photo moves, not the person. For the system both are the same change from outside to inside. Someone
    // who already stood there can be the first event. Then this one joins the incident without another alert.
    await page.getByRole("region", { name: /^Events, / }).getByRole("button", { name: /moved from outside to inside/ }).first().click({ timeout: 60_000 });
    const evidence = page.getByRole("region", { name: "Evidence", exact: true });
    const snapshot = evidence.getByRole("img", { name: /^Snapshot: Person/ }).first();
    await expect.poll(() => snapshot.evaluate((i: HTMLImageElement) => i.naturalWidth), { timeout: 20_000 }).toBeGreaterThan(300);
    await expect(evidence.getByRole("button", { name: /^Clip,/ }).first()).toBeVisible({ timeout: 40_000 });
    // 11 and 12: why there is an incident, and how urgent it is.
    await expect(page.getByRole("region", { name: "Incident", exact: true }).getByText("“Turnstile” is set to high")).toBeVisible();
    await expect(page.getByRole("region", { name: "Why this was reported" }).getByText(/moved from outside to inside/)).toBeVisible();
    await picture("incident");
  });

  await test.step("18. The investigator explains it from the records", async () => {
    await page.getByRole("link", { name: "Investigate" }).click();
    const summary = page.getByRole("region", { name: "Summary" });
    await expect(summary.getByText(/North gate/).first()).toBeVisible();
    await expect(summary.getByText(/No person has confirmed it/)).toBeVisible();
    await expect(page.getByRole("region", { name: "Timeline" }).getByRole("listitem").first()).toBeVisible();
    await picture("investigator");
    await page.getByRole("button", { name: "Open incident" }).click();
  });

  await test.step("19. The operator judges the event, acknowledges and resolves", async () => {
    await page.getByRole("button", { name: "Right", exact: true }).first().click();
    await expect(page.getByText(/^Right, says E2E Root/).first()).toBeVisible();
    await page.getByRole("button", { name: "Acknowledge", exact: true }).click();
    await expect(page.getByText("New → Acknowledged")).toBeVisible();
    const incident = page.url();
    await page.goto("/cameras");
    await page.getByRole("button", { name: "Stop North gate" }).click();
    await page.goto(incident);
    await page.getByRole("button", { name: "Resolve" }).click();
    await dialog.getByLabel("Note").fill("Checked on site.");
    await page.getByRole("button", { name: "Resolve incident" }).click();
    await expect(page.getByRole("button", { name: "Reopen" })).toBeVisible();
  });

  await test.step("20. It is found in the records and in the report", async () => {
    await page.goto("/search");
    await page.getByLabel("Question").fill("people entering the turnstile today");
    await page.getByRole("button", { name: "Search", exact: true }).click();
    await expect(page.getByRole("cell", { name: /restricted zone “Turnstile”/ }).first()).toBeVisible();
    await page.goto("/reports");
    await expect(page.getByRole("region", { name: "By rule" }).getByRole("row", { name: /^Turnstile/ })).toBeVisible();
    await picture("report");
  });

  await test.step("21. The judged event counts in the evaluation", async () => {
    await page.goto("/lab");
    await expect(page.getByRole("region", { name: "What operators say" }).getByRole("row", { name: /Restricted zone entry/ }).first()).toBeVisible();
    const download = page.waitForEvent("download");
    await page.getByRole("button", { name: "Export judged events" }).click();
    expect((await download).suggestedFilename()).toMatch(/\.csv$/);
    await picture("evaluation");
  });
});
