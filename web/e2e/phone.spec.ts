import { expect, test } from "@playwright/test";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));

test("on a phone: drawing above, review below, nothing off-screen", async ({ page }) => {
  await page.goto("/");
  await page.getByTestId("file").setInputFiles(resolve(HERE, ".tmp", "loo.pdf"));
  await page.getByRole("button", { name: "Upload and measure" }).click();
  await expect(page.getByRole("status")).toBeHidden({ timeout: 60_000 });
  await expect(page.getByTestId("current")).toBeVisible();
  await expect(page.getByTestId("drawing")).toBeVisible();
  await expect(page.locator("aside.left")).toBeHidden();
  await expect(page.getByRole("button", { name: "Plot 2", exact: true })).toBeVisible();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow).toBeLessThanOrEqual(0);
  await page.getByTestId("current").getByRole("button", { name: /^Accept/ }).click();
  await expect(page.locator(".progress b")).toHaveText("1");
  await page.getByRole("tab", { name: "Quantities" }).click();
  await expect(page.getByRole("button", { name: "Download Excel" })).toBeVisible();
});
