import { test } from "@playwright/test"
import { API_URL } from "./env"
import { expect, login } from "./fixtures"

test("two tabs renew an expired session at the same moment and stay signed in", async ({ page, context }) => {
  await login(page, "viewer")
  await page.goto("/cases")
  const other = await context.newPage()
  await other.goto("/cases")
  await expect(other.getByRole("heading", { name: "Vakalar" })).toBeVisible()

  // Both tabs find the access token expired at the same moment; the answers take a while.
  await page.evaluate(() => localStorage.setItem("sentinelflow_token", "expired"))
  await context.route(`${API_URL}/api/v1/auth/refresh`, async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 300))
    await route.continue()
  })
  const tabs = [page, other]
  await Promise.all(tabs.map((tab) => tab.getByRole("button", { name: "Yenile" }).click()))
  await page.waitForTimeout(3000)

  for (const tab of tabs) {
    await expect(tab).toHaveURL(/\/cases$/)
    await expect(tab.getByText(/toplam$/)).toBeVisible()
  }
  expect(await page.evaluate(() => localStorage.getItem("sentinelflow_token"))).not.toBe("expired")
})

test("an account that signs in in another tab keeps its session when an old refresh answers", async ({ page, context }) => {
  await login(page, "viewer")
  await page.goto("/cases")
  const other = await context.newPage()
  await other.goto("/cases")
  await expect(other.getByRole("heading", { name: "Vakalar" })).toBeVisible()

  let answer = () => {}
  const answered = new Promise<void>((resolve) => (answer = resolve))
  await context.route(`${API_URL}/api/v1/auth/refresh`, async (route) => {
    const response = await route.fetch() // the server has renewed the viewer's session
    await answered
    await route.fulfill({ response })
  })
  await page.evaluate(() => localStorage.setItem("sentinelflow_token", "expired"))
  const asked = page.waitForRequest(`${API_URL}/api/v1/auth/refresh`)
  await page.getByRole("button", { name: "Yenile" }).click()
  await asked

  await other.getByRole("button", { name: "Çıkış yap" }).click()
  await login(other, "analyst")
  const stored = () => other.evaluate(() => localStorage.getItem("sentinelflow_refresh_token"))
  const analyst = await stored()
  const revoked = page.waitForRequest(`${API_URL}/api/v1/auth/logout`)
  answer()
  await revoked // the late answer has arrived

  expect(await stored()).toBe(analyst)
  await other.goto("/cases")
  await expect(other.getByText(/toplam$/)).toBeVisible()
  await expect(other).toHaveURL(/\/cases$/)
})

test("the other tabs follow a sign-out and the account that signs in next", async ({ page, context }) => {
  await login(page, "viewer")
  await page.goto("/cases")
  const other = await context.newPage()
  await other.goto("/cases")
  await expect(other.getByRole("heading", { name: "Vakalar" })).toBeVisible()

  await page.getByRole("button", { name: "Çıkış yap" }).click()
  await expect(other).toHaveURL(/\/login$/)

  await login(page, "analyst")
  await expect(other).toHaveURL(/\/dashboard$/)
  await other.locator('a[href="/cases"]').first().click() // no reload: that would read the account again
  await expect(other.getByRole("banner").getByText("E2E analyst")).toBeVisible()
})
