import { test, expect, type Page } from "@playwright/test";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";
const url =
  process.env.RIFT_PLAYGROUND_URL ||
  pathToFileURL(resolve("../playground/index.html")).href;
const file = (name: string, text: string) => ({
  name,
  mimeType: "text/plain",
  buffer: Buffer.from(text),
});
const ask = async (page: Page, q: string) => {
  await page.locator("#query").fill(q);
  await page.locator("#query").press("Enter");
};
const note = [
  "# Workbook",
  "",
  "The weather project downloads temperatures from a public archive and saves a table.",
  "Run the weather exercise from the project folder:",
  "",
  "~~~bash",
  "python collect.py",
  "~~~",
  "Example text <img src='https://example.invalid/pixel'> is inert.",
  "An unrelated homeowner uses a weatherproof bag.",
  "Run the sales exercise:",
  "~~~",
  "python sales.py",
  "~~~",
].join("\n");

for (const width of [1360, 390]) {
  test(
    "file answers and citations stay local at " + width + "px",
    async ({ page }) => {
      const failures: string[] = [],
        sent: string[] = [];
      page.on("pageerror", (err) => failures.push(err.message));
      await page.setViewportSize({ width, height: 900 });
      await page.goto(url);
      page.on("request", (request) => sent.push(request.url()));
      const answer = page.locator("#answer");
      await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
      await expect(answer).toContainText("Open-Meteo");
      await expect(answer).toContainText("python get_data.py");
      await page.getByText("How do I run it?", { exact: true }).click();
      await expect(answer.locator("article")).toHaveCount(1);
      await page
        .locator("#files")
        .setInputFiles(file("Private-local-name.md", note));
      await expect(page.locator("#resultTitle")).toHaveText("Summary");
      await expect(answer).not.toContainText("Open-Meteo");
      await ask(page, "weather");
      await expect(answer).toContainText("python collect.py");
      await expect(answer).not.toContainText("weatherproof");
      await expect(answer).not.toContainText("sales.py");
      await ask(page, "How do I run the weather exercise?");
      await expect(answer.locator("article")).toHaveCount(1);
      await answer.locator(".cite").click();
      await expect(page.locator("#original mark")).toContainText(
        "python collect.py",
      );
      await expect(page.locator("#location")).toHaveText("Source lines 4–8");
      await expect(page.locator("img")).toHaveCount(0);
      await page.locator("#exit").click();
      await page.locator("#commands").click();
      await expect(answer).toContainText("python sales.py");
      await ask(page, "What's the weather today?");
      await expect(answer).toContainText("live conditions");
      await expect(page.locator("#copyAnswer")).toBeDisabled();
      await ask(page, "w");
      await expect(answer).toContainText("No matching passage");
      await ask(page, "inert");
      await expect(answer).toContainText("<img");
      await expect(page.locator("img")).toHaveCount(0);
      await ask(page, "weather");
      await page.locator("#preview summary").click();
      await page.locator("#limit").selectOption("256");
      const prompt = await page.locator("#prompt").innerText();
      expect(Buffer.byteLength(prompt)).toBeLessThanOrEqual(256);
      expect(prompt).toContain("weather");
      await page.locator("#theme").click();
      await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
      await expect
        .poll(() => page.evaluate(() => document.documentElement.scrollWidth))
        .toBeLessThanOrEqual(width);
      await page.locator("#privacy").click();
      await expect(page.locator("#explain")).toContainText("IP addresses");
      await page.locator("#dismiss").click();
      expect(page.url()).toBe(url);
      expect(
        await page.evaluate(() =>
          [JSON.stringify(localStorage), JSON.stringify(sessionStorage)].join(
            " ",
          ),
        ),
      ).not.toMatch(/weather|Private-local-name|collect\.py/);
      expect(failures).toEqual([]);
      expect(sent).toEqual([]);
      await page.reload();
      await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
      await expect(page.locator("#sources")).not.toContainText(
        "Private-local-name",
      );
      await expect(answer).toContainText("Open-Meteo");
    },
  );
}
test("CSV calculations use complete columns and preserve row citations", async ({
  page,
}) => {
  await page.goto(url);
  const sent: string[] = [];
  page.on("request", (r) => sent.push(r.url()));
  await page
    .locator("#files")
    .setInputFiles(
      file(
        "log.csv",
        'City,Temperature,Sales,Missing\n"Paris, FR",17,0.10,\nBerlin,-3,0.20,7\nLyon,16,0.30,8',
      ),
    );
  await expect(page.locator("#total")).toHaveText("1");
  const answer = page.locator("#answer");
  await page.getByRole("button", { name: "Average Temperature" }).click();
  await expect(answer).toContainText("3 rows = 10");
  await ask(page, "What is the minimum temperature?");
  await expect(answer).toContainText("3 rows = -3");
  await answer.locator(".cite").click();
  await expect(page.locator("#original mark")).toHaveText("Berlin,-3,0.20,7");
  await page.locator("#exit").click();
  await ask(page, "total Sales");
  await expect(answer).toContainText("3 rows = 0.6");
  await ask(page, "average Missing");
  await expect(answer).toContainText("Every row needs a number");
  await expect(page.locator("#resultTitle")).not.toHaveText("Calculation");
  await page
    .locator("#files")
    .setInputFiles(file("second.csv", "Sales\n12\n14"));
  await expect(page.locator("#total")).toHaveText("2");
  await ask(page, "total sales");
  await expect(answer.locator("article")).toHaveCount(2);
  await expect(answer).toContainText("2 rows = 26");
  expect(sent).toEqual([]);
});
test("paste, edit, duplicate checks, citations and Unicode export", async ({
  page,
}) => {
  await page.goto(url);
  await page.locator("#paste").click();
  await page.locator("#name").fill("notes.md");
  await page
    .locator("#body")
    .fill(
      "München hosts Europa.\nMünchen hosts Europa.\nDelivery is due on Friday.",
    );
  await page.locator("#edit button.primary").click();
  await ask(page, '"München hosts"');
  await expect(page.locator("#answer article")).toHaveCount(1);
  await page.locator("#inspect").click();
  await expect(page.locator("#matches")).toContainText("Duplicate");
  await page
    .getByRole("button", { name: "Read notes.md", exact: true })
    .click();
  await page.locator("#editSource").click();
  await page
    .locator("#body")
    .fill("München hosts Europa.\nDelivery is due on Monday.");
  await page.locator("#edit button.primary").click();
  await page
    .locator("#suggestions")
    .getByText("Dates", { exact: true })
    .click();
  await expect(page.locator("#answer")).toContainText("Monday");
  await ask(page, "Europa");
  const onDownload = page.waitForEvent("download");
  await page.locator("#download").click();
  const download = await onDownload;
  expect(download.suggestedFilename()).toBe("rift-answer.txt");
  const stream = await download.createReadStream();
  const chunks: Buffer[] = [];
  for await (const chunk of stream) chunks.push(chunk);
  expect(Buffer.concat(chunks).toString()).toContain(
    "München hosts Europa.\n[notes.md · L1]",
  );
  await page.locator("#files").setInputFiles(file("notes.md", "conflict"));
  await expect(page.locator("#error")).toContainText("different name");
  await page.getByLabel("Remove notes.md").click();
  await expect(page.locator("#total")).toHaveText("0");
  await expect(page.locator("#answer")).not.toContainText("Europa");
});

test("follow-ups use local context until reset", async ({ page }) => {
  await page.goto(url);
  await page
    .locator("#files")
    .setInputFiles(file("project.md", "Meridian owns Atlas."));
  await ask(page, "Who owns Atlas?");
  await ask(page, "Who owns it?");
  await expect(page.locator("#answer")).toContainText("Meridian");
  await expect(page.locator("#prompt")).toContainText("[history]");
  await page.locator("#newChat").click();
  await ask(page, "Who owns Atlas?");
  await expect(page.locator("#prompt")).not.toContainText("[history]");
});
