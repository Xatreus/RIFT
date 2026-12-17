import { test, expect } from "@playwright/test";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";

for (const width of [1360, 390]) {
  test("browser search stays local at " + width + "px", async ({ page }) => {
    const failures: string[] = [],
      sent: string[] = [];
    page.on("pageerror", (error) => failures.push(error.message));
    await page.setViewportSize({ width, height: 900 });
    await page.goto(
      process.env.RIFT_PLAYGROUND_URL ||
        pathToFileURL(resolve("../playground/index.html")).href,
    );
    page.on("request", (req) => sent.push(req.url()));
    await expect(page.locator("#matches")).toContainText(
      "Orion runs on Delta.",
    );
    await expect(page.locator("#matches")).toContainText(
      "Nimbus runs on Delta.",
    );
    await expect
      .poll(() => page.evaluate(() => document.documentElement.scrollWidth))
      .toBeLessThanOrEqual(width);
    await page.screenshot({
      path: "test-results/browser-" + width + ".png",
      fullPage: true,
    });
    await page.getByText("Who owns Atlas?", { exact: true }).click();
    await expect(page.locator("article").first()).toContainText(
      "Meridian owns Atlas.",
    );
    await page.getByText("+ Paste text").click();
    await page.locator("#name").fill("notes.txt");
    await page
      .locator("#body")
      .fill(
        "München hosts Europa. <img src=x> Europa uses an archive. München hosts Europa.",
      );
    await page.getByText("Save note").click();
    await page.locator("#query").fill("Europa");
    await page.locator("#query").press("Enter");
    await expect(page.locator("#matches")).toContainText("Duplicate");
    await expect(page.locator("#matches img")).toHaveCount(0);
    await page.locator("#limit").selectOption("256");
    await page.locator("#preview summary").click();
    const text = await page.locator("#prompt").innerText();
    expect(text).toContain("München");
    expect(Buffer.byteLength(text)).toBeLessThanOrEqual(256);
    expect(text).not.toContain("Atlas");
    await page.locator("#files").setInputFiles({
      name: "a.md",
      mimeType: "text/markdown",
      buffer: Buffer.from("Europa moved to Frankfurt."),
    });
    await expect(page.locator("#total")).toHaveText("2");
    await page.getByLabel("Remove notes.txt").click();
    await expect(page.locator("article").first()).toContainText("Frankfurt");
    await page.getByLabel("Question").fill("Absentkeyword");
    await page.getByLabel("Question").press("Enter");
    await expect(page.locator("#copy")).toBeDisabled();
    expect(failures).toEqual([]);
    expect(sent).toEqual([]);
  });
}
