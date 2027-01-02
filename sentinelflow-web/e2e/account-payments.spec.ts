import { randomInt } from "node:crypto"
import { API_URL } from "./env"
import { apiToken, expect, login, test } from "./fixtures"

// The stored payments of an account. They come from PostgreSQL, so the e2e API
// shows them although it runs without Neo4j and without a model.

test("viewer follows a payment from one account to the other", async ({ page, request }) => {
  const account = () => `TR${Array.from({ length: 24 }, () => randomInt(10)).join("")}`
  const [sender, receiver] = [account(), account()]
  const sent = await request.post(`${API_URL}/api/v1/transactions`, {
    headers: { Authorization: `Bearer ${await apiToken(request, "analyst")}` },
    data: {
      sender_iban: sender, sender_name: "Ayşe Gönderen",
      receiver_iban: receiver, receiver_name: "Burak Alıcı",
      amount: 1250.5, currency: "EUR",
    },
  })
  expect(sent.ok(), await sent.text()).toBeTruthy()

  await login(page, "viewer")
  await page.goto("/graph")
  await page.getByLabel("IBAN").fill(sender)
  await page.getByRole("button", { name: "Göster" }).click()
  const payments = page.getByRole("region", { name: "Son işlemler" })
  const row = payments.getByRole("row").nth(1)
  for (const text of ["Giden", "Burak Alıcı", "1.250,50 EUR", "skorlanmadı"]) {
    await expect(row).toContainText(text)
  }

  await row.getByRole("button", { name: `${receiver} hesabını aç` }).click()
  await expect(page.getByLabel("IBAN")).toHaveValue(receiver)
  await expect(row).toContainText("Gelen")
  await expect(row).toContainText("Ayşe Gönderen")
})
