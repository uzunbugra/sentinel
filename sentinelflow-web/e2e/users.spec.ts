import { test, type Page } from "@playwright/test"
import { API_URL, USERS } from "./env"
import { apiToken, expect, login } from "./fixtures"
import { seed } from "./seed"

// SF-604 and the Sprint 6 exit gate: an admin opens an analyst account, the
// account signs in, and cannot sign in (or go on) once it is closed.

const PASSWORD = "Yeni-Hesap-7"

async function signIn(page: Page, username: string, password: string): Promise<void> {
  await page.goto("/login")
  await page.getByPlaceholder("admin").fill(username)
  await page.getByPlaceholder("••••••••").fill(password)
  await page.getByRole("button", { name: "Giriş Yap" }).click()
}

test("admin opens an analyst account, resets its password and closes it", async ({
  page,
  browser,
}) => {
  const tag = `u${Date.now().toString(36)}`
  const username = `e2e_${tag}`
  const other = await browser.newContext()
  try {
    await login(page, "admin")
    await page.getByRole("link", { name: "Kullanıcılar" }).click()
    const form = page.getByRole("form", { name: "Yeni hesap" })
    await form.getByLabel("Kullanıcı adı").fill(username)
    await form.getByLabel("Ad soyad").fill("E2E Yeni Analist")
    await form.getByLabel("E-posta").fill(`${username}@example.com`)
    await form.getByLabel("Parola").fill("Ilk-Parola-1")
    await form.getByRole("combobox", { name: "Rol" }).selectOption("analyst")
    await form.getByRole("button", { name: "Hesap oluştur" }).click()
    await expect(page.getByRole("status")).toContainText(`${username} hesabı oluşturuldu.`)

    await page.getByRole("button", { name: `${username} parolasını sıfırla` }).click()
    const dialog = page.getByRole("dialog", { name: `Parola sıfırla: ${username}` })
    await dialog.getByLabel("Yeni parola").fill(PASSWORD)
    await dialog.getByRole("button", { name: "Parolayı sıfırla" }).click()
    await expect(page.getByRole("status")).toContainText("parolası sıfırlandı")

    // The new analyst works in their own browser session.
    const analyst = await other.newPage()
    await signIn(analyst, username, PASSWORD)
    await expect(analyst).toHaveURL(/\/dashboard$/)
    await expect(analyst.getByRole("link", { name: "Skorlama" })).toBeVisible()
    await expect(analyst.getByRole("link", { name: "Kullanıcılar" })).toHaveCount(0)

    await page.getByRole("button", { name: `${username} hesabını kapat` }).click()
    await expect(page.getByRole("status")).toContainText("oturumları sonlandırıldı")

    // The open session ends with its next request, and signing in fails.
    await analyst.goto("/cases")
    await expect(analyst).toHaveURL(/\/login$/)
    await signIn(analyst, username, PASSWORD)
    await expect(analyst.getByText("Hesabınız kapalı. Yöneticinize başvurun.")).toBeVisible()
  } finally {
    await other.close()
    seed("cleanup", "--tag", tag)
  }
})

test("analyst has no user administration, also not in the API", async ({ page, request }) => {
  await login(page, "analyst")
  await page.goto("/users")
  await expect(page.getByText("Kullanıcı yönetimi yalnız yönetici rolü içindir.")).toBeVisible()

  const headers = { Authorization: `Bearer ${await apiToken(request, "analyst")}` }
  expect((await request.get(`${API_URL}/api/v1/users`, { headers })).status()).toBe(403)
  const created = await request.post(`${API_URL}/api/v1/users`, {
    headers,
    data: {
      username: `${USERS.analyst}_2`,
      email: "e2e_2@example.com",
      full_name: "x",
      password: PASSWORD,
      role: "admin",
    },
  })
  expect(created.status()).toBe(403)
})
