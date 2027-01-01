import { expect, login, test } from "./fixtures"

test("viewer finds an alert by its whole id", async ({ page, alert }) => {
  await login(page, "viewer")
  await page.goto("/alerts")
  const row = page.getByRole("button").filter({ hasText: alert.senderName })
  const box = page.getByRole("searchbox", { name: "Alarm, işlem veya IBAN ara" })

  await box.fill("ALERT-YOK")
  await box.press("Enter")
  await expect(page.getByText("Alarm bulunamadı")).toBeVisible()

  await box.fill(alert.alertId.toLowerCase())
  await box.press("Enter")
  await expect(row).toBeVisible()
  await expect(page.getByText("1 toplam")).toBeVisible()
})
