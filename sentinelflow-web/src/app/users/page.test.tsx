import { beforeEach, describe, expect, it, vi } from "vitest"
import userEvent from "@testing-library/user-event"
import { render, screen, waitFor, within } from "@testing-library/react"
import type { User } from "@/lib/auth"

const mocks = vi.hoisted(() => ({ user: null as User | null }))
vi.mock("@/lib/auth", async (orig) => ({ ...(await orig()), apiRequest: vi.fn() }))
vi.mock("@/contexts/auth-context", () => ({
  useAuth: () => ({ user: mocks.user, isAuthenticated: !!mocks.user, logout: vi.fn() }),
}))
vi.mock("@/hooks/use-websocket", () => ({
  useWebSocket: () => ({ isConnected: false, alerts: [] }),
}))

import { apiRequest, ApiError } from "@/lib/auth"
import type { Account } from "@/lib/users"
import UsersPage from "./page"

const mockApi = vi.mocked(apiRequest)

const account = (username: string, role: Account["role"], status = "active"): Account => ({
  user_id: `id-${username}`,
  username,
  email: `${username}@example.com`,
  full_name: `Ad ${username}`,
  role,
  status,
  last_login: null,
})

let accounts: Account[]

beforeEach(() => {
  mocks.user = { ...account("yonetici", "admin"), is_active: true, created_at: "" }
  accounts = [account("ayse", "analyst"), account("yonetici", "admin")]
  mockApi.mockReset()
  mockApi.mockImplementation(async (url, init) => {
    if (!init?.method) return accounts
    if (init.method === "PATCH") {
      const body = JSON.parse(String(init.body))
      const target = accounts.find((a) => url.endsWith(a.user_id))!
      const status = body.active === undefined ? target.status : body.active ? "active" : "inactive"
      return { ...target, role: body.role ?? target.role, status }
    }
    return undefined
  })
})

const row = async (name: RegExp) => screen.findByRole("row", { name })
const conflict = (code: string) => new ApiError(409, "Request failed (409)", { code, message: "x" })

describe("UsersPage", () => {
  it.each(["analyst", "viewer"] as const)("requests nothing for the %s role", (role) => {
    mocks.user = { ...mocks.user!, role }
    render(<UsersPage />)
    expect(screen.getByRole("alert")).toHaveTextContent(/yalnız yönetici/)
    expect(mockApi).not.toHaveBeenCalled()
  })

  it("closes and reopens an account", async () => {
    render(<UsersPage />)
    const ayse = await row(/^ayse/)
    await userEvent.click(within(ayse).getByRole("button", { name: "ayse hesabını kapat" }))
    expect(await screen.findByRole("status")).toHaveTextContent("oturumları sonlandırıldı")
    expect(within(ayse).getByText("Kapalı")).toBeInTheDocument()
    expect(mockApi).toHaveBeenLastCalledWith("/api/v1/users/id-ayse", {
      method: "PATCH",
      body: JSON.stringify({ active: false }),
    })
    await userEvent.click(within(ayse).getByRole("button", { name: "ayse hesabını aç" }))
    expect(await within(ayse).findByText("Açık")).toBeInTheDocument()
  })

  it("explains why the last admin cannot be changed", async () => {
    render(<UsersPage />)
    mockApi.mockRejectedValueOnce(conflict("last_admin"))
    await userEvent.selectOptions(await screen.findByLabelText("ayse rolü"), "viewer")
    expect(await screen.findByRole("alert")).toHaveTextContent(/Son etkin yönetici/)
    expect(screen.getByLabelText("ayse rolü")).toHaveValue("analyst")
  })

  it("offers no actions on the admin's own account", async () => {
    render(<UsersPage />)
    const own = await row(/^yonetici/)
    expect(within(own).queryByRole("button")).not.toBeInTheDocument()
    expect(within(own).getByRole("combobox")).toBeDisabled()
  })

  it("checks the form, creates the account and clears the password", async () => {
    render(<UsersPage />)
    await row(/^ayse/)
    const form = within(screen.getByRole("form", { name: "Yeni hesap" }))
    await userEvent.type(form.getByLabelText("Kullanıcı adı"), "mehmet")
    await userEvent.type(form.getByLabelText("Ad soyad"), "Mehmet Demir")
    await userEvent.type(form.getByLabelText("E-posta"), "mehmet@example.com")
    await userEvent.type(form.getByLabelText("Parola"), "kisa")
    await userEvent.click(form.getByRole("button", { name: "Hesap oluştur" }))
    expect(form.getByRole("alert")).toHaveTextContent("Parola: en az 8 karakter")
    expect(mockApi).toHaveBeenCalledTimes(1)

    await userEvent.type(form.getByLabelText("Parola"), "Parola12")
    await userEvent.selectOptions(form.getByLabelText("Rol"), "analyst")
    mockApi.mockRejectedValueOnce(conflict("username_taken"))
    await userEvent.click(form.getByRole("button", { name: "Hesap oluştur" }))
    expect(await form.findByRole("alert")).toHaveTextContent("Bu kullanıcı adı zaten var.")

    mockApi.mockResolvedValueOnce(account("mehmet", "analyst"))
    await userEvent.click(form.getByRole("button", { name: "Hesap oluştur" }))
    expect(await screen.findByRole("status")).toHaveTextContent("mehmet hesabı oluşturuldu.")
    expect(form.getByLabelText("Parola")).toHaveValue("")
  })

  it("resets a password in a dialog", async () => {
    render(<UsersPage />)
    await userEvent.click(await screen.findByRole("button", { name: "ayse parolasını sıfırla" }))
    const dialog = screen.getByRole("dialog", { name: "Parola sıfırla: ayse" })
    await userEvent.type(within(dialog).getByLabelText("Yeni parola"), "Yeni-Parola-1")
    await userEvent.click(within(dialog).getByRole("button", { name: "Parolayı sıfırla" }))
    await waitFor(() => expect(dialog).not.toBeInTheDocument())
    expect(mockApi).toHaveBeenLastCalledWith("/api/v1/users/id-ayse/reset-password", {
      method: "POST",
      body: JSON.stringify({ new_password: "Yeni-Parola-1" }),
    })
    expect(screen.getByRole("status")).toHaveTextContent("parolası sıfırlandı")
  })
})
