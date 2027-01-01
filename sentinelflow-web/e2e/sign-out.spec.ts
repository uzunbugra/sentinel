import { test } from "@playwright/test"
import { API_URL } from "./env"
import { expect, login } from "./fixtures"

test("signing out ends the session on the server", async ({ page, request }) => {
  await login(page, "viewer")
  await page.goto("/cases") // without the 3D drawing of the dashboard, which slows clicks here
  const refreshToken = await page.evaluate(() => localStorage.getItem("sentinelflow_refresh_token"))
  expect(refreshToken).toBeTruthy()

  const answered = page.waitForResponse((res) => res.url().endsWith("/auth/logout"))
  await page.getByRole("button", { name: "Çıkış yap" }).click()
  await expect(page).toHaveURL(/\/login$/)
  expect((await answered).status()).toBe(200)

  const refreshed = await request.post(`${API_URL}/api/v1/auth/refresh`, {
    data: { refresh_token: refreshToken },
  })
  expect(refreshed.status()).toBe(401)
})

test("the dashboard can be left by signing out", async ({ page }) => {
  await login(page, "analyst")
  const header = page.getByRole("banner")
  await expect(header).toContainText("E2E analyst")
  await header.getByRole("button", { name: "Çıkış yap" }).click()
  await expect(page).toHaveURL(/\/login$/)
})
