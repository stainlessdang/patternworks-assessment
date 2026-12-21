import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));

const TMP = resolve(HERE, ".tmp");
const truth: Record<string, number> = JSON.parse(readFileSync(resolve(TMP, "truth.json"), "utf-8"));

async function uploadAndMeasure(page: Page, name: string) {
  await page.goto("/");
  await page.getByTestId("file").setInputFiles(resolve(TMP, "loo.pdf"));
  await page.getByTestId("name").fill(name);
  await page.getByRole("button", { name: "Upload and measure" }).click();
  await expect(page.getByRole("status")).toBeVisible();              // stage progress while it runs
  await expect(page.getByRole("status")).toBeHidden({ timeout: 60_000 });
  await expect(page.getByTestId("current")).toBeVisible();
}

const qty = async (page: Page, condition: string) => {
  const row = page.locator(".quantities tbody tr", { hasText: condition }).first();
  return parseFloat((await row.locator("td").last().innerText()).replace(/[^\d.]/g, ""));
};

test("upload, review Claude's proposal with the keyboard, export", async ({ page }) => {
  await uploadAndMeasure(page, "House LOO");
  await expect(page.locator(".badge")).toContainText("to look at");     // the Wet rooms check warns about LOO

  // Claude's proposal comes first: the LOO judged wet, with its MR items for the estimator to accept
  const card = page.getByTestId("current");
  await expect(card).toContainText("LOO");
  await expect(card).toContainText("Claude");
  const before = await page.locator(".progress").innerText();
  await page.keyboard.press("a");
  await expect(page.locator(".progress")).not.toHaveText(before);

  // with the proposals accepted, MR quantities match the drawing's true values
  await page.getByRole("tab", { name: "Quantities" }).click();
  expect(await qty(page, "MR ground floor ceilings")).toBeCloseTo(truth.mr_gf_ceiling, 1);
  expect(await qty(page, "Timber partitions MR")).toBeCloseTo(truth.partitions_mr, 1);
  expect(await qty(page, "Timber partitions")).toBeCloseTo(truth.partitions, 1);
  // one verdict on the room covers the mirrored plot too
  const plotsShown = page.getByLabel("Plots shown");
  await plotsShown.selectOption("2");
  expect(await qty(page, "MR ground floor ceilings")).toBeCloseTo(truth.mr_gf_ceiling, 1);
  // all plots: the quantities are the pair's, twice one plot
  await plotsShown.selectOption("all");
  expect(await qty(page, "MR ground floor ceilings")).toBeCloseTo(2 * truth.mr_gf_ceiling, 1);
  await plotsShown.selectOption("1");

  // the door rule shows the other number before you switch to it
  const partitions = page.locator(".quantities tbody tr", { hasText: "Timber partitions" }).first();
  await expect(partitions).toContainText("Excluding doors");
  await page.getByRole("button", { name: "Left out" }).click();
  expect(await qty(page, "Timber partitions")).toBeLessThan(truth.partitions - 1);
  await page.getByRole("button", { name: "Measured through" }).click();

  const dl = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download Excel" }).click();
  expect((await dl).suggestedFilename()).toMatch(/House LOO - quantities plot 1\.xlsx/);
  await expect(page.getByTestId("saved")).toHaveText("Saved");
});

test("decisions survive a re-run, and undo works", async ({ page }) => {
  await uploadAndMeasure(page, "House rerun");
  await page.keyboard.press("j");
  await page.keyboard.press("r");                       // reject one proposal
  await page.keyboard.press("a");                       // and, straight away, accept the next
  await expect(page.locator(".progress b")).toHaveText("2");
  const decided = "2";
  await page.keyboard.press("Control+z");
  await expect(page.locator(".progress b")).not.toHaveText(decided);
  await page.keyboard.press("a");
  await expect(page.locator(".progress b")).toHaveText(decided);
  await expect(page.getByTestId("saved")).toHaveText("Saved");

  await page.getByRole("button", { name: "Re-run agent" }).click();
  await expect(page.getByRole("status")).toBeVisible();
  await expect(page.getByRole("status")).toBeHidden({ timeout: 60_000 });
  await expect(page.locator(".progress b")).toHaveText(decided);
});

test("the checks tab explains the takeoff, with the technical detail tucked away", async ({ page }) => {
  await uploadAndMeasure(page, "House checks");
  // clicking the same spot again reaches the shapes stacked under it, smallest first
  await page.getByRole("button", { name: "Fit", exact: true }).click();
  // a drag moves the drawing: it never highlights text, and never changes the selection
  const stage = page.locator(".stage");
  const before = await stage.evaluate((el) => (el as HTMLElement).style.transform);
  const area = (await page.getByTestId("drawing").boundingBox())!;
  for (let i = 0; i < 2; i++) {
    await page.mouse.move(area.x + area.width * 0.3, area.y + area.height * 0.4);
    await page.mouse.down();
    await page.mouse.move(area.x + area.width * 0.5, area.y + area.height * 0.55, { steps: 8 });
    await page.mouse.up();
  }
  expect(await stage.evaluate((el) => (el as HTMLElement).style.transform)).not.toBe(before);
  expect(await page.evaluate(() => String(getSelection()))).toBe("");
  await expect(page.locator(".stackhint")).toBeHidden();
  await page.getByRole("button", { name: "Fit", exact: true }).click();
  const boxes = await page.locator(".stage svg path.shape").evaluateAll((els) =>
    els.map((e) => e.getBoundingClientRect()).filter((r) => r.width > 8).map((r) => ({ x: r.x, y: r.y, w: r.width, h: r.height })));
  const small = boxes.sort((a, b) => a.w * a.h - b.w * b.h)[0];
  const spot = { x: small.x + small.w / 2, y: small.y + small.h / 2 };
  await page.mouse.click(spot.x, spot.y);
  await expect(page.locator(".stackhint")).toContainText(/^1 of \d+ shapes here/);
  await page.mouse.click(spot.x, spot.y);
  await expect(page.locator(".stackhint")).toContainText(/^2 of \d+ shapes here/);
  await page.keyboard.press("Shift+Tab");
  await expect(page.locator(".stackhint")).toContainText(/^1 of /);
  await page.keyboard.press("Escape");
  await expect(page.locator(".stackhint")).toBeHidden();

  // every room the agent found is outlined and can be selected; the layer can be hidden
  expect(await page.locator(".stage svg g.room").count()).toBeGreaterThan(0);
  const roomBox = (await page.locator(".stage svg g.room polygon").first().boundingBox())!;
  const inRoom = { x: roomBox.x + roomBox.width / 2, y: roomBox.y + roomBox.height / 2 };
  const hint = page.locator(".stackhint");
  for (let i = 0; i < 4; i++) {
    await page.mouse.click(inRoom.x, inRoom.y);
    if ((await hint.count()) && (await hint.innerText()).includes("Room:")) break;
  }
  await expect(page.locator(".stackhint")).toContainText("Room:");
  await expect(page.locator(".inspector .panel-head")).toContainText("Room");
  await page.getByRole("button", { name: "Rooms", exact: true }).click();
  await expect(page.locator(".stage svg g.room")).toHaveCount(0);
  await expect(page.locator(".stackhint")).toBeHidden();
  await page.getByRole("button", { name: "Rooms", exact: true }).click();

  // Shift+click builds a selection: the header counts it, and Shift+click again takes a shape out
  const second = boxes.find((b) => Math.abs(b.x - small.x) > 20 || Math.abs(b.y - small.y) > 20)!;
  await page.mouse.click(spot.x, spot.y);
  await page.keyboard.down("Shift");
  await page.mouse.click(second.x + second.w / 2, second.y + second.h / 2);
  await expect(page.locator(".selcount")).toContainText("2 selected");
  await expect(page.getByRole("button", { name: /Accept all/ })).toBeVisible();
  await page.mouse.click(second.x + second.w / 2, second.y + second.h / 2);
  await page.keyboard.up("Shift");
  await expect(page.locator(".selcount")).toBeHidden();
  await page.keyboard.press("Escape");

  // the plot toggles on the drawing and the dropdown are one setting
  const plotsShown = page.getByLabel("Plots shown");
  const shapes = page.locator(".stage svg .shape");
  const plot1Only = await shapes.count();
  const toggle1 = page.getByRole("button", { name: "Plot 1", exact: true });
  const toggle2 = page.getByRole("button", { name: "Plot 2", exact: true });
  await expect(toggle1).toBeDisabled();                       // the only plot shown can't be hidden
  await toggle2.click();
  await expect(toggle2).toHaveAttribute("aria-pressed", "true");
  await expect(plotsShown).toHaveValue("all");
  expect(await shapes.count()).toBeGreaterThan(plot1Only);
  await toggle1.click();
  await expect(plotsShown).toHaveValue("2");
  await expect(toggle2).toBeDisabled();
  await plotsShown.selectOption("1");
  await expect(toggle1).toHaveAttribute("aria-pressed", "true");
  await expect(toggle2).toHaveAttribute("aria-pressed", "false");
  await page.locator(".badge").click();
  await expect(page.locator(".checks li")).not.toHaveCount(0);
  await expect(page.locator(".rooms")).toContainText("LOO");
  await expect(page.getByText("Fingerprint")).toBeHidden();
  await page.getByText("Technical details").click();
  await expect(page.getByText("Fingerprint")).toBeVisible();
});
