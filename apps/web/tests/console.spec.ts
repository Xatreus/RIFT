import { test, expect } from "@playwright/test";
test("trace, retrieve and assemble", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "default" }).click();
  await page
    .getByLabel("Namespace", { exact: true })
    .fill(process.env.RIFT_TEST_SPACE || "e2e-" + Date.now());
  if (process.env.RIFT_TEST_KEY)
    await page.locator('input[name="key"]').fill(process.env.RIFT_TEST_KEY);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await page.getByText("Index sample notes").click();
  await expect(page.locator(".entity")).toHaveCount(7);
  await page.locator(".entity", { hasText: "Atlas" }).click();
  await expect(page.locator("aside h2")).toHaveText("Atlas");
  await expect(page.locator(".react-flow__edge").first()).toBeVisible();
  await page.screenshot({ path: "test-results/graph.png", fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth))
    .toBeLessThanOrEqual(390);
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.getByText("Retrieval", { exact: true }).click();
  await page.getByLabel("Query").fill("Atlas");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(page.getByText(/gateway.md/).first()).toBeVisible();
  await page.getByText("Context", { exact: true }).click();
  await page.getByLabel(/Save up to four/).check();
  await page.getByLabel("Query").fill("Who owns Atlas?");
  await page.getByText("Run inference").click();
  await expect(page.getByText("Assembled prompt")).toBeVisible();
  await expect(page.locator("pre").first()).toContainText(
    "Meridian owns Atlas. [gateway.md@1#0]",
  );
  await page.getByLabel("Local strategy").selectOption("fusion");
  await page.getByLabel("Query").fill("Who owns it?");
  await page.getByText("Run inference").click();
  await expect(page.getByText(/fusion ·/)).toBeVisible();
  await expect(page.locator("pre").last()).toContainText("Who owns Atlas?");
  await page.getByRole("button", { name: "New chat" }).click();
  await expect(page.getByLabel("Query")).toHaveValue("");
  await page.getByText("Sources", { exact: true }).click();
  await page.getByRole("button", { name: "Add document", exact: true }).click();
  await page.locator("input[type=file]").setInputFiles({
    name: "test.md",
    mimeType: "text/markdown",
    buffer: Buffer.from("Phoenix runs on Delta."),
  });
  await page.getByRole("button", { name: "Index document" }).click();
  const source = page.locator("article").filter({ hasText: "test.md" });
  await expect(source).toBeVisible();
  page.once("dialog", (dialog) => dialog.accept());
  await source.getByText("Remove source").click();
  await expect(source).toHaveCount(0);
});
