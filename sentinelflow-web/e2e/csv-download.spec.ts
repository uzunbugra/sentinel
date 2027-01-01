import { readFile } from "node:fs/promises"
import { expect, login, test } from "./fixtures"

test("analyst downloads the alerts as CSV, viewer cannot", async ({ page, alert }) => {
  await login(page, "analyst")
  await page.goto("/alerts")
  const waiting = page.waitForEvent("download")
  await page.getByRole("button", { name: "CSV indir" }).click()
  const file = await waiting
  expect(file.suggestedFilename()).toMatch(/^alarmlar-\d{4}-\d{2}-\d{2}\.csv$/)
  const text = await readFile(await file.path(), "utf8")
  expect(text).toMatch(/^\uFEFFAlarm;Zaman;Tip;/)
  expect(text).toContain(alert.alertId)

  await page.goto("/cases")
  await expect(page.getByRole("button", { name: "CSV indir" })).toBeVisible()

  await page.getByRole("button", { name: "Çıkış yap" }).click()
  await login(page, "viewer")
  await page.goto("/alerts")
  await expect(page.getByRole("button", { name: "Yenile" })).toBeVisible()
  await expect(page.getByRole("button", { name: "CSV indir" })).toHaveCount(0)
})
