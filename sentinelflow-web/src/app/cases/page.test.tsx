import { beforeEach, describe, expect, it, vi } from "vitest"
import userEvent from "@testing-library/user-event"
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import type { User } from "@/lib/auth"

const mocks = vi.hoisted(() => ({
  user: null as User | null,
}))
vi.mock("@/lib/auth", async (orig) => ({ ...(await orig()), apiRequest: vi.fn() }))
vi.mock("@/contexts/auth-context", () => ({
  useAuth: () => ({
    user: mocks.user,
    isLoading: false,
    isAuthenticated: !!mocks.user,
    login: vi.fn(),
    logout: vi.fn(),
    refreshUser: vi.fn(),
  }),
}))
vi.mock("@/hooks/use-websocket", () => ({
  useWebSocket: () => ({ isConnected: false, alerts: [] }),
}))

import { apiRequest, ApiError } from "@/lib/auth"
import { config } from "@/lib/config"
import CasesPage from "./page"

const mockApi = vi.mocked(apiRequest)

const sampleUser: User = {
  user_id: "u1",
  username: "analyst",
  email: "a@x.com",
  full_name: "A",
  role: "analyst",
  is_active: true,
  created_at: "2026-01-01T00:00:00Z",
}

const sampleCase = {
  case_id: "CASE-001",
  title: "Kara para aklama şüphesi",
  description: "Şüpheli işlem zinciri tespit edildi",
  status: "new",
  priority: "P1",
  primary_fraud_type: "money_laundering",
  alert_count: 3,
  total_amount: 152000,
  amounts_by_currency: { EUR: 2000, TRY: 150000 },
  max_severity: "high",
  assigned_to: null,
  created_at: "2026-01-15T10:00:00Z",
  updated_at: "2026-01-15T10:00:00Z",
  sla_breached: false,
}

const casesResponse = {
  total: 1,
  page: 1,
  page_size: 20,
  cases: [sampleCase],
}

const statsResponse = {
  total: 12,
  open: 7,
  closed: 5,
}

function mockApiResolve() {
  mockApi.mockImplementation(async (endpoint: string) => {
    if (endpoint.includes("/stats")) return statsResponse
    return casesResponse
  })
}

beforeEach(() => {
  mocks.user = sampleUser
  mockApi.mockReset()
})

describe("CasesPage", () => {
  it("filtreler ve yenile düğmesi erişilebilir adlarıyla bulunur", async () => {
    mockApiResolve()
    render(<CasesPage />)
    await screen.findByText("Kara para aklama şüphesi")
    expect(screen.getByRole("combobox", { name: "Durum filtresi" })).toBeInTheDocument()
    expect(screen.getByRole("combobox", { name: "Öncelik filtresi" })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Yenile" })).toBeEnabled()
  })

  it("sayfalama gezinmesi adlandırılmıştır ve önceki düğmesi kilitlidir", async () => {
    mockApi.mockImplementation(async (endpoint) => {
      if (endpoint.includes("/stats")) return statsResponse
      return { ...casesResponse, total: 40 }
    })
    render(<CasesPage />)
    const nav = await screen.findByRole("navigation", { name: "Sayfalama" })
    expect(within(nav).getByRole("button", { name: "Önceki" })).toBeDisabled()
    expect(within(nav).getByRole("button", { name: "Sonraki" })).toBeEnabled()
  })

  it("filtre değişince ilk sayfaya döner", async () => {
    mockApi.mockImplementation(async (endpoint) =>
      endpoint.includes("/stats") ? statsResponse : { ...casesResponse, total: 40 }
    )
    const lists = () => mockApi.mock.calls.map(([url]) => url).filter((url) => url.includes("page="))
    render(<CasesPage />)
    fireEvent.click(await screen.findByRole("button", { name: "Sonraki" }))
    await waitFor(() => expect(lists().at(-1)).toContain("page=2&"))
    fireEvent.change(screen.getByLabelText("Öncelik filtresi"), { target: { value: "P1" } })
    await waitFor(() => expect(lists().at(-1)).toMatch(/[?]page=1&.*priority=P1/))
  })

  it("açık vakaları ve bana atananları süzer", async () => {
    mockApiResolve()
    const user = userEvent.setup()
    const lastList = () => mockApi.mock.calls.map(([url]) => url).filter((url) => url.includes("page=")).at(-1)
    render(<CasesPage />)
    await screen.findByText("Kara para aklama şüphesi")
    await user.selectOptions(screen.getByLabelText("Durum filtresi"), "Açık olanlar")
    await waitFor(() => expect(lastList()).toBe(`${config.endpoints.cases}?page=1&page_size=20&is_open=true`))
    await user.click(screen.getByLabelText("Bana atanan"))
    await waitFor(() =>
      expect(lastList()).toBe(`${config.endpoints.cases}?page=1&page_size=20&is_open=true&assigned_to=analyst`)
    )
    await user.selectOptions(screen.getByLabelText("Durum filtresi"), "Kapatıldı")
    await user.click(screen.getByLabelText("Bana atanan"))
    await waitFor(() => expect(lastList()).toBe(`${config.endpoints.cases}?page=1&page_size=20&status=closed`))
  })

  it("önceki filtrenin geç gelen yanıtı listeyi değiştirmez", async () => {
    let answerFirst!: (value: unknown) => void
    mockApi.mockImplementation((endpoint) => {
      if (endpoint.includes("/stats")) return Promise.resolve(statsResponse)
      if (endpoint.includes("priority=P1"))
        return Promise.resolve({ ...casesResponse, cases: [{ ...sampleCase, title: "P1 vakası" }] })
      return new Promise((done) => { answerFirst = done })
    })
    render(<CasesPage />)
    fireEvent.change(screen.getByLabelText("Öncelik filtresi"), { target: { value: "P1" } })
    expect(await screen.findByText("P1 vakası")).toBeInTheDocument()
    await act(async () => { answerFirst({ ...casesResponse, total: 99 }) })
    expect(screen.getByText("P1 vakası")).toBeInTheDocument()
    expect(screen.queryByText("Kara para aklama şüphesi")).toBeNull()
  })

  it("yenile düğmesi sayaçları da yeniler", async () => {
    mockApiResolve()
    render(<CasesPage />)
    await screen.findByText("Kara para aklama şüphesi")
    const stats = () => mockApi.mock.calls.filter(([url]) => url.includes("/stats")).length
    const before = stats()
    await userEvent.click(screen.getByRole("button", { name: "Yenile" }))
    await waitFor(() => expect(stats()).toBe(before + 1))
  })

  it("shows the loading state while the list is being fetched", () => {
    mockApi.mockImplementation(() => new Promise(() => {}))
    render(<CasesPage />)
    expect(screen.getByRole("status")).toHaveTextContent("Vakalar yükleniyor...")
  })

  it("renders the case list and the stats row when both calls resolve", async () => {
    mockApiResolve()
    render(<CasesPage />)

    // Case row
    expect(await screen.findByText("Kara para aklama şüphesi")).toBeInTheDocument()

    // Stats row
    const totalCard = screen.getByText("Toplam").closest("div")
    expect(totalCard).toHaveTextContent("12")
    const openCard = screen.getByText("Açık").closest("div")
    expect(openCard).toHaveTextContent("7")

    // Both endpoints were requested through the auth client
    const endpoints = mockApi.mock.calls.map((call) => call[0])
    expect(endpoints).toContain(`${config.endpoints.cases}?page=1&page_size=20`)
    expect(endpoints).toContain(`${config.endpoints.cases}/stats`)
  })

  it("shows the error state and recovers after retry", async () => {
    mockApi.mockImplementation(async (endpoint: string) => {
      if (endpoint.includes("/stats")) return statsResponse
      throw new ApiError(0, "Network error")
    })
    render(<CasesPage />)

    const alert = await screen.findByRole("alert")
    expect(alert).toHaveTextContent("Sunucuya ulaşılamıyor. Bağlantınızı kontrol edin.")

    mockApiResolve()
    await userEvent.click(screen.getByRole("button", { name: "Tekrar dene" }))

    expect(await screen.findByText("Kara para aklama şüphesi")).toBeInTheDocument()
  })

  it("shows the empty state when there are no cases", async () => {
    mockApi.mockImplementation(async (endpoint: string) => {
      if (endpoint.includes("/stats")) return statsResponse
      return { total: 0, page: 1, page_size: 20, cases: [] }
    })
    render(<CasesPage />)

    expect(await screen.findByText("Vaka bulunamadı")).toBeInTheDocument()
  })

  it("vaka satırı detay bağlantısıdır ve pending_info ortak etiketini kullanır", async () => {
    mockApi.mockImplementation(async (endpoint: string) => {
      if (endpoint.includes("/stats")) return statsResponse
      return { ...casesResponse, cases: [{
        ...sampleCase,
        status: "pending_info",
        created_at: "2026-10-12T21:30:00+00:00",
      }] }
    })
    render(<CasesPage />)
    const row = await screen.findByRole("link", { name: /Kara para aklama şüphesi/ })
    expect(row).toHaveAttribute("href", "/cases/CASE-001")
    expect(row).toHaveTextContent("2.000 EUR + 150.000 TRY")
    expect(row).toHaveTextContent("Bilgi Bekleniyor")
    expect(row).toHaveTextContent("13.10.2026")
  })
})
