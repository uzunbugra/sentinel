import AxeBuilder from "@axe-core/playwright"
import type { Page } from "@playwright/test"
import { expect, login, openAlert, test } from "./fixtures"

/** What WCAG 2.1 AA rules out and a program can see: contrast, names, labels, structure. */
async function expectAccessible(page: Page): Promise<void> {
  const { violations } = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze()
  expect(
    violations.flatMap((rule) => rule.nodes.map((node) => `${rule.id}: ${node.html}`))
  ).toEqual([])
}

test("the public pages can be read and used by everyone", async ({ page }) => {
  await page.goto("/")
  // Sections fade in when they are reached: read the page to its end like a visitor.
  for (const section of await page.locator("section, footer").all()) {
    await section.scrollIntoViewIfNeeded()
    await section.evaluate((element) => element.scrollIntoView({ block: "end" }))
    await page.waitForTimeout(300)
  }
  await expect(async () => expectAccessible(page)).toPass({ timeout: 20_000 })

  await page.goto("/login")
  await page.getByLabel("Şifre", { exact: true }).fill("x")
  await page.getByRole("button", { name: "Şifreyi göster" }).click()
  await expect(page.getByRole("button", { name: "Şifreyi gizle" })).toBeVisible()
  await expectAccessible(page)
})

for (const path of ["dashboard", "alerts", "cases", "graph", "kyc", "score", "users"]) {
  test(`/${path} can be read and used by everyone`, async ({ page, alert }) => {
    await login(page, "admin")
    if (path === "alerts") await openAlert(page, alert)
    else await page.goto(`/${path}`)
    await expect(page.getByRole("main").getByText(/Yükleniyor/)).toHaveCount(0)
    await expectAccessible(page)
  })
}

test("a case and the dialog that opens it can be read and used by everyone", async ({
  page,
  alert,
}) => {
  await login(page, "admin")
  await openAlert(page, alert)
  await page.getByRole("button", { name: "Vaka Oluştur", exact: true }).click()
  const dialog = page.getByRole("dialog")
  await expect(dialog).toBeVisible()
  await expectAccessible(page)
  await dialog.getByRole("button", { name: "Vaka oluştur", exact: true }).click()
  await page.getByRole("link", { name: /^CASE-/ }).click()
  await expect(page.getByRole("region", { name: "İşlem geçmişi" })).toBeVisible()
  await expect(page.getByRole("main").getByText(/Yükleniyor/)).toHaveCount(0)
  await expectAccessible(page)
})
