import { expect, test } from "@playwright/test"

// `text-base` is a colour in this theme (the background's), not a font size.
test("the first paragraph of the landing page can be read on a wide screen", async ({ page }) => {
  await page.goto("/")
  const intro = page.getByText("Kafka üzerinden akan işlemleri")
  await expect(intro).toBeVisible()
  const [text, background] = await intro.evaluate((element) => [
    getComputedStyle(element).color,
    getComputedStyle(document.body).backgroundColor,
  ])
  expect(text).not.toBe(background)
})
