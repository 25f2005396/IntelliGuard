import { expect, test } from "@playwright/test";
import { addVideoCamera, drawLargeZone, signIn } from "./helpers";

test.beforeEach(({ page }) => signIn(page));

test("related events form one explained incident, which people prioritise and judge", async ({ page }) => {
  test.setTimeout(150_000); // Loading the model takes about 20 seconds.
  const dialog = page.getByRole("dialog");
  await page.goto("/correlation");
  await page.getByRole("button", { name: "Add correlation rule" }).click();
  await dialog.getByLabel("Name").fill("Long visit");
  await expect(dialog.getByText("Choose 2 to 5 types of events.")).toBeVisible();
  await dialog.getByLabel("Restricted zone entry").check();
  await dialog.getByLabel("Loitering").check();
  await dialog.getByLabel("Priority is at least").selectOption("Critical");
  await dialog.getByRole("button", { name: "Save rule" }).click();
  await expect(page.getByRole("row", { name: /Long visit.*Restricted zone entry, Loitering.*same object.*Critical/ })).toBeVisible();

  await addVideoCamera(page, "Archive", "street.avi");
  await page.goto("/zones");
  await page.getByLabel("Camera", { exact: true }).selectOption("Archive");
  await page.getByRole("button", { name: "Add zone" }).click();
  await drawLargeZone(page);
  await page.getByLabel("Name").fill("Shelves");
  await page.getByLabel("Report stays longer than, seconds").fill("1");
  await page.getByLabel("Importance of this place").selectOption("High");
  await page.getByRole("button", { name: "Save zone" }).click();
  await page.goto("/cameras");
  await page.getByRole("button", { name: "Start Archive" }).click();
  await expect(page.getByText(/^Archive: Now critical\./).first()).toBeVisible({ timeout: 90_000 });
  await page.getByRole("button", { name: "Stop Archive" }).click();

  await page.goto("/incidents");
  await page.getByLabel("Search").fill("Shelves");
  await page.getByRole("link", { name: "Restricted zone entry: Shelves" }).first().click();
  const graph = page.getByRole("region", { name: "How the events are related" });
  await graph.getByRole("button", { name: /^Loitering, Medium/ }).first().click();
  await expect(graph.getByText(/^Correlation rule: “Long visit”/)).toBeVisible();
  const facts = page.getByRole("region", { name: "Incident", exact: true });
  await expect(facts.getByText("high importance of this zone")).toBeVisible();
  await expect(facts.getByText(/combination “Long visit” makes it critical/)).toBeVisible();

  await page.getByRole("link", { name: "Investigate" }).click();
  const summary = page.getByRole("region", { name: "Summary" });
  await expect(summary.getByText(/events were recorded at Archive within/)).toBeVisible();
  await expect(summary.getByText(/No person has confirmed it/)).toBeVisible();
  await expect(page.getByRole("region", { name: "Interpretations, not facts" }).getByText(/fit the correlation rule “Long visit”/)).toBeVisible();
  await expect(page.getByRole("region", { name: "What a person should do next" }).getByText(/^1\.Acknowledge the incident/)).toBeVisible();
  await summary.getByRole("button", { name: /^Restricted zone entry, Archive/ }).first().click();
  await expect(dialog.getByRole("region", { name: "Why this was reported" })).toBeVisible();
  await dialog.getByRole("button", { name: "Close" }).click();
  await page.getByRole("button", { name: "Open incident" }).click();

  await page.getByRole("button", { name: "Right", exact: true }).click();
  await expect(page.getByText(/^Right, says E2E Root/)).toBeVisible();
  await page.getByLabel("Priority").selectOption("Low");
  await expect(facts.getByText("Set by E2E Root.")).toBeVisible();
  await page.getByRole("button", { name: "Use calculated priority" }).click();
  await expect(page.getByText("Priority calculated again: critical")).toBeVisible();

  await page.goto("/search");
  await page.getByLabel("Question").fill("Show people entering the shelf after 1 January 2020");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(page.getByRole("button", { name: "Remove filter: rule Shelves" })).toBeVisible();
  await expect(page.getByRole("cell", { name: /restricted zone “Shelves”/ }).first()).toBeVisible();
  await page.getByLabel("Question").fill("Which cameras recorded loitering?");
  await page.getByLabel("Question").press("Enter");
  await expect(page.getByRole("row", { name: /^Archive/ })).toBeVisible();
  await page.getByLabel("Question").fill("events in the kitchen");
  await page.getByLabel("Question").press("Enter");
  await expect(page.getByText(/No zone or camera is called “kitchen”/)).toBeVisible();

  await page.goto("/anomalies");
  await expect(page.getByRole("row", { name: /Archive.*Calibrating.*of 100 tracks needed/ })).toBeVisible();
  await expect(page.getByRole("button", { name: "Set baseline of Archive" })).toBeDisabled();
  await page.getByRole("button", { name: "Settings of Archive" }).click();
  await dialog.getByLabel("Normal movement that may be reported, %").fill("50");
  await expect(dialog.getByText("Use 0.1 to 20")).toBeVisible();
  await dialog.getByRole("button", { name: "Cancel" }).click();
});

test("people open incidents and report what was missed", async ({ page }) => {
  await page.goto("/incidents");
  await page.getByRole("button", { name: "Open an incident" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Title").fill("Broken lock at the back door");
  await dialog.getByLabel("Description").fill("Found during the evening round.");
  await dialog.getByLabel("Priority").selectOption("High");
  await dialog.getByRole("button", { name: "Open incident" }).click();
  await expect(page.getByRole("heading", { name: "Broken lock at the back door" })).toBeVisible();
  await expect(page.getByText("Found during the evening round.")).toBeVisible();
  await expect(page.getByText("Opened by E2E Root")).toBeVisible();

  await addVideoCamera(page, "Back door", "small.avi");
  await page.goto("/events");
  await page.getByRole("button", { name: "Report a missed event" }).click();
  await dialog.getByLabel("Camera").selectOption("Back door");
  await dialog.getByLabel("What happened").selectOption("Running");
  await dialog.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByText("Missed event recorded")).toBeVisible();
});
