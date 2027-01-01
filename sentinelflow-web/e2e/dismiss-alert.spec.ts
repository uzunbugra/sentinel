import { expect, login, openAlert, test } from "./fixtures"

test("analyst dismisses an alert with a reason and a viewer reads it", async ({ page, alert }) => {
  await login(page, "analyst")
  await openAlert(page, alert)
  await page.getByLabel("Reddetme nedeni (isteğe bağlı)").fill("Maaş & prim ödemesi")
  await page.getByRole("button", { name: "Reddet (False Positive)" }).click()
  await expect(page.getByText(/^e2e_analyst · /)).toBeVisible()

  await page.getByRole("button", { name: "Çıkış yap" }).click()
  await login(page, "viewer")
  await openAlert(page, alert)
  await expect(page.getByText(/^e2e_analyst · /)).toBeVisible()
  await expect(page.getByText("Maaş & prim ödemesi")).toBeVisible()
  await expect(page.getByLabel("Reddetme nedeni (isteğe bağlı)")).toHaveCount(0)
})
