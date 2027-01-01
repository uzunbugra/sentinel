import { beforeEach, describe, expect, it, vi } from "vitest"
import userEvent from "@testing-library/user-event"
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import type { User } from "@/lib/auth"

const mocks = vi.hoisted(() => ({
  user: null as User | null,
  wsAlerts: [] as Record<string, unknown>[],
  isConnected: false,
  query: "",
}))
vi.mock("@/lib/auth", async (orig) => ({ ...(await orig()), apiRequest: vi.fn() }))
vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams(mocks.query) }))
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
  useWebSocket: () => ({ isConnected: mocks.isConnected, alerts: mocks.wsAlerts }),
}))
vi.mock("@/components/layout/header", () => ({
  Header: () => <header data-testid="mock-header" />,
}))

import { apiRequest, ApiError } from "@/lib/auth"
import { config } from "@/lib/config"
import { legacyEnsembleEvidence, mlEvidence } from "@/test/ml-fixtures"
import AlertsPage from "./page"

const mockApi = vi.mocked(apiRequest)

// -----------------------------------------------------------------------------
// Fixtures
// -----------------------------------------------------------------------------

const analyst: User = {
  user_id: "u1",
  username: "analyst",
  email: "a@x.com",
  full_name: "A",
  role: "analyst",
  is_active: true,
  created_at: "2026-01-01T00:00:00Z",
}

const viewer: User = { ...analyst, user_id: "u2", username: "viewer", role: "viewer" }

const sampleAlert = {
  alert_id: "alert-1",
  fraud_type: "mule_account",
  severity: "high",
  confidence: 0.87,
  transaction_id: "tx-1",
  sender_iban: "TR111111111111111111111111",
  sender_name: "Ali Yılmaz",
  sender_city: "İstanbul",
  receiver_iban: "TR222222222222222222222222",
  receiver_name: "Ayşe Demir",
  receiver_city: "Ankara",
  amount: 15500,
  currency: "TRY",
  title: "Şüpheli transfer",
  description: "Şüpheli mule hesap aktivitesi tespit edildi.",
  detected_at: "2026-01-15T10:30:00Z",
  is_dismissed: false,
  case_id: null,
}

const dismissal = {
  is_dismissed: true,
  dismissed_by: "analyst",
  dismissed_at: "2026-01-15T11:00:00Z",
  dismissed_reason: "Maaş & prim",
}

const listResponse = {
  total: 1,
  page: 1,
  page_size: 20,
  alerts: [sampleAlert],
}

const emptyResponse = {
  total: 0,
  page: 1,
  page_size: 20,
  alerts: [],
}

// -----------------------------------------------------------------------------
// Tests
// -----------------------------------------------------------------------------

beforeEach(() => {
  mocks.user = null
  mocks.wsAlerts = []
  mocks.isConnected = false
  mocks.query = ""
  mockApi.mockReset()
})

describe("Alarmdan vaka akışı", () => {
  const caseResponse = { case_id: "CASE-123", title: "İnceleme" }

  async function openDialog(alert = sampleAlert) {
    mocks.user = analyst
    mockApi.mockResolvedValueOnce({ ...listResponse, alerts: [alert] })
    render(<AlertsPage />)
    const user = userEvent.setup()
    await user.click(await screen.findByText("Ali Yılmaz → Ayşe Demir"))
    await user.click(screen.getByRole("button", { name: "Vaka Oluştur" }))
    return { user, dialog: within(screen.getByRole("dialog")) }
  }

  it("yeni vaka için doğru POST gövdesini gönderir, satır ve seçili alarmı günceller", async () => {
    const { user, dialog } = await openDialog()
    expect(dialog.getByLabelText("Başlık")).toHaveValue("Mule Hesap — Ali Yılmaz")
    await user.clear(dialog.getByLabelText("Başlık"))
    await user.type(dialog.getByLabelText("Başlık"), "  Transfer incelemesi  ")
    await user.selectOptions(dialog.getByLabelText("Öncelik"), "P2")
    await user.type(dialog.getByLabelText("Açıklama (isteğe bağlı)"), "İncelenecek")
    mockApi.mockResolvedValueOnce(caseResponse)
    await user.click(dialog.getByRole("button", { name: "Vaka oluştur" }))
    expect(mockApi).toHaveBeenLastCalledWith(config.endpoints.cases, {
      method: "POST",
      body: JSON.stringify({ title: "Transfer incelemesi", description: "İncelenecek", priority: "P2", alert_ids: ["alert-1"] }),
    })
    expect(screen.queryByRole("dialog")).toBeNull()
    expect(screen.getByRole("link", { name: "CASE-123" })).toHaveAttribute("href", "/cases/CASE-123")
    // Reselecting reads the updated list item rather than selectedAlert state.
    await user.click(screen.getByText("Ali Yılmaz → Ayşe Demir"))
    expect(screen.getByRole("link", { name: "CASE-123" })).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Vaka Oluştur" })).toBeNull()
  })

  it("açık vakaları listeler ve seçilen vakaya alarmı bağlar", async () => {
    const { user, dialog } = await openDialog()
    mockApi.mockResolvedValueOnce({ cases: [caseResponse] })
    await user.click(dialog.getByLabelText("Mevcut vakaya bağla"))
    expect(mockApi).toHaveBeenLastCalledWith("/api/v1/cases?is_open=true&page_size=100&page=1")
    await user.selectOptions(await dialog.findByLabelText("Açık vaka"), "CASE-123")
    mockApi.mockResolvedValueOnce(caseResponse)
    await user.click(dialog.getByRole("button", { name: "Alarmı bağla" }))
    expect(mockApi).toHaveBeenLastCalledWith(config.endpoints.caseAlerts("CASE-123"), {
      method: "POST", body: JSON.stringify({ alert_id: "alert-1" }),
    })
    expect(screen.queryByRole("dialog")).toBeNull()
    expect(screen.getByRole("link", { name: "CASE-123" })).toBeInTheDocument()
  })

  it("art arda iki gönderimde yalnızca tek POST başlatır", async () => {
    const { dialog } = await openDialog()
    let resolve!: (value: typeof caseResponse) => void
    mockApi.mockReturnValueOnce(new Promise((done) => { resolve = done }))
    const button = dialog.getByRole("button", { name: "Vaka oluştur" })
    act(() => { fireEvent.click(button); fireEvent.click(button) })
    expect(mockApi.mock.calls.filter(([, options]) => options?.method === "POST")).toHaveLength(1)
    expect(button).toBeDisabled()
    await act(async () => { resolve(caseResponse) })
    expect(screen.queryByRole("dialog")).toBeNull()
  })

  it("409 alert_already_linked mesajını ve vaka bağlantısını gösterip alarmı günceller", async () => {
    const { user, dialog } = await openDialog()
    mockApi.mockRejectedValueOnce(new ApiError(409, "Request failed (409)", {
      code: "alert_already_linked", message: "Already linked", case_id: "CASE-456",
    }))
    await user.click(dialog.getByRole("button", { name: "Vaka oluştur" }))
    expect(dialog.getByRole("alert")).toHaveTextContent("Bu alarm zaten CASE-456 vakasına bağlı.")
    expect(dialog.getByRole("link")).toHaveAttribute("href", "/cases/CASE-456")
    expect(dialog.getByRole("button", { name: "Vaka oluştur" })).toBeDisabled()
    await user.click(dialog.getByRole("button", { name: "Kapat" }))
    await user.click(screen.getByText("Ali Yılmaz → Ayşe Demir"))
    expect(screen.getByRole("link", { name: "CASE-456" })).toHaveAttribute("href", "/cases/CASE-456")
    expect(screen.queryByRole("button", { name: "Vaka Oluştur" })).toBeNull()
  })

  it.each([
    [new ApiError(409, "Request failed (409)", { code: "alert_dismissed", message: "dismissed" }), "Reddedilmiş alarm vakaya bağlanamaz."],
    [new ApiError(409, "Request failed (409)", { code: "case_not_open", message: "closed" }), "Seçilen vaka kapalı; alarm eklenemez."],
    [new ApiError(422, "Request failed (422)", [{ msg: "invalid" }]), "Gönderilen bilgiler geçersiz."],
    [new ApiError(403, "Forbidden"), "Bu işlem için yetkiniz yok."],
    [new ApiError(404, "Not found"), "Kayıt bulunamadı."],
    [new ApiError(0, "Network error"), "Sunucuya ulaşılamıyor. Bağlantınızı kontrol edin."],
  ])("%s hatasında mesaj gösterir ve diyaloğu açık tutar", async (error, message) => {
    const { user, dialog } = await openDialog()
    mockApi.mockRejectedValueOnce(error)
    await user.click(dialog.getByRole("button", { name: "Vaka oluştur" }))
    expect(dialog.getByRole("alert")).toHaveTextContent(message)
    expect(screen.getByRole("dialog")).toBeInTheDocument()
    expect(dialog.getByRole("button", { name: "Vaka oluştur" })).toBeEnabled()
  })

  it("reddedilmiş alarmda vaka düğmesini göstermez", async () => {
    mocks.user = analyst
    mockApi.mockResolvedValueOnce({ ...listResponse, alerts: [{ ...sampleAlert, is_dismissed: true }] })
    render(<AlertsPage />)
    await userEvent.setup().click(await screen.findByText("Ali Yılmaz → Ayşe Demir"))
    expect(screen.queryByRole("button", { name: "Vaka Oluştur" })).toBeNull()
  })

  it("boş veya yalnızca boşluk içeren başlık gönderilemez", async () => {
    const { user, dialog } = await openDialog()
    await user.clear(dialog.getByLabelText("Başlık"))
    expect(dialog.getByRole("button", { name: "Vaka oluştur" })).toBeDisabled()
    await user.type(dialog.getByLabelText("Başlık"), "   ")
    expect(dialog.getByRole("button", { name: "Vaka oluştur" })).toBeDisabled()
    fireEvent.submit(dialog.getByRole("button", { name: "Vaka oluştur" }).closest("form")!)
    expect(mockApi.mock.calls.filter(([, options]) => options?.method === "POST")).toHaveLength(0)
  })

  it("açık vaka yüklenirken ve liste boşken gönderimi engeller", async () => {
    const { user, dialog } = await openDialog()
    let resolve!: (value: { cases: [] }) => void
    mockApi.mockReturnValueOnce(new Promise((done) => { resolve = done }))
    await user.click(dialog.getByLabelText("Mevcut vakaya bağla"))
    expect(dialog.getByRole("status")).toHaveTextContent("Açık vakalar yükleniyor...")
    expect(dialog.getByRole("button", { name: "Alarmı bağla" })).toBeDisabled()
    await act(async () => { resolve({ cases: [] }) })
    expect(dialog.getByText("Açık vaka bulunamadı.")).toBeInTheDocument()
    expect(dialog.getByRole("button", { name: "Alarmı bağla" })).toBeDisabled()
  })

  it("açık vaka listesinin yükleme hatası tekrar denenebilir", async () => {
    const { user, dialog } = await openDialog()
    mockApi.mockRejectedValueOnce(new ApiError(0, "Network error"))
    await user.click(dialog.getByLabelText("Mevcut vakaya bağla"))
    expect(await dialog.findByRole("alert")).toHaveTextContent("Sunucuya ulaşılamıyor.")
    expect(dialog.getByRole("button", { name: "Alarmı bağla" })).toBeDisabled()
    mockApi.mockResolvedValueOnce({ cases: [caseResponse] })
    await user.click(dialog.getByRole("button", { name: "Tekrar dene" }))
    expect(await dialog.findByLabelText("Açık vaka")).toBeInTheDocument()
  })

  it("odak diyalog içinde kalır; Escape kapatır ve odağı açan düğmeye döndürür", async () => {
    const { user, dialog } = await openDialog()
    const modal = screen.getByRole("dialog")
    expect(modal).toHaveAttribute("aria-modal", "true")
    expect(modal).toHaveFocus()
    await user.tab({ shift: true })
    expect(dialog.getByRole("button", { name: "Vaka oluştur" })).toHaveFocus()
    await user.tab()
    expect(dialog.getByLabelText("Yeni vaka")).toHaveFocus()
    await user.keyboard("{Escape}")
    expect(screen.queryByRole("dialog")).toBeNull()
    expect(screen.getByRole("button", { name: "Vaka Oluştur" })).toHaveFocus()
  })
})

describe("Alarmlar sayfası", () => {
  it("adresteki alarm listede olmasa da açılır", async () => {
    mocks.query = "alert=ALERT-OLD"
    const old = { ...sampleAlert, alert_id: "ALERT-OLD", sender_name: "Eski Gönderen" }
    mockApi.mockImplementation(async (url) => url.endsWith("/alerts/ALERT-OLD") ? old : listResponse)
    render(<AlertsPage />)
    expect(await screen.findByText("Eski Gönderen")).toBeInTheDocument()
    expect(screen.getByText("Ali Yılmaz → Ayşe Demir")).toBeInTheDocument()
  })

  it("adresteki alarm yoksa bunu söyler; listeden başka alarm seçilebilir", async () => {
    mocks.query = "alert=ALERT-YOK"
    mockApi.mockImplementation(async (url) => {
      if (url.endsWith("/alerts/ALERT-YOK")) throw new ApiError(404, "Alert ALERT-YOK not found")
      return listResponse
    })
    render(<AlertsPage />)
    expect(await screen.findByText("ALERT-YOK numaralı alarm bulunamadı.")).toBeInTheDocument()
    await userEvent.setup().click(screen.getByText("Ali Yılmaz → Ayşe Demir"))
    expect(screen.getByRole("heading", { name: "Alarm Detayı" })).toBeInTheDocument()
  })

  it("adlandırılmış filtrelerden Tab ve Enter ile alarm detayına ulaşılır", async () => {
    mockApi.mockResolvedValue(listResponse)
    render(<AlertsPage />)
    await screen.findByText("Ali Yılmaz → Ayşe Demir")
    const user = userEvent.setup()
    await user.tab()
    expect(screen.getByRole("searchbox", { name: "Alarm, işlem veya IBAN ara" })).toHaveFocus()
    await user.tab()
    expect(screen.getByRole("combobox", { name: "Seviye filtresi" })).toHaveFocus()
    await user.tab()
    expect(screen.getByRole("combobox", { name: "Tip filtresi" })).toHaveFocus()
    await user.tab()
    expect(screen.getByRole("combobox", { name: "Durum filtresi" })).toHaveFocus()
    await user.tab()
    expect(screen.getByRole("button", { name: "Yenile" })).toHaveFocus()
    await user.tab()
    const row = screen.getByRole("button", { name: /Ali Yılmaz → Ayşe Demir/ })
    expect(row).toHaveFocus()
    expect(row).toHaveAttribute("aria-pressed", "false")
    await user.keyboard("{Enter}")
    expect(screen.getByText("Alarm Detayı")).toBeInTheDocument()
    expect(row).toHaveAttribute("aria-pressed", "true")
    expect(screen.getByText("Gönderen").tagName).toBe("DT")
    expect(screen.getByText("Ali Yılmaz").closest("dd")).not.toBeNull()
  })

  it("Space tuşu da alarm seçer", async () => {
    mockApi.mockResolvedValue(listResponse)
    render(<AlertsPage />)
    const row = await screen.findByRole("button", { name: /Ali Yılmaz → Ayşe Demir/ })
    row.focus()
    await userEvent.keyboard(" ")
    expect(row).toHaveAttribute("aria-pressed", "true")
    expect(screen.getByText("Alarm Detayı")).toBeInTheDocument()
  })

  it("sayfalama gezinmesi adlandırılmıştır ve ilk sayfada önceki kilitlidir", async () => {
    mockApi.mockResolvedValue({ ...listResponse, total: 40 })
    render(<AlertsPage />)
    const nav = await screen.findByRole("navigation", { name: "Sayfalama" })
    expect(within(nav).getByRole("button", { name: "Önceki" })).toBeDisabled()
    expect(within(nav).getByRole("button", { name: "Sonraki" })).toBeEnabled()
  })

  it("filtre değişince ilk sayfaya döner", async () => {
    mockApi.mockResolvedValue({ ...listResponse, total: 40 })
    render(<AlertsPage />)
    const user = userEvent.setup()
    await user.click(await screen.findByRole("button", { name: "Sonraki" }))
    await waitFor(() => expect(mockApi).toHaveBeenLastCalledWith(expect.stringContaining("page=2&")))
    await user.selectOptions(screen.getByLabelText("Seviye filtresi"), "critical")
    await waitFor(() =>
      expect(mockApi).toHaveBeenLastCalledWith(expect.stringMatching(/[?]page=1&.*severity=critical/))
    )
  })

  it("alarm saatini ve detay tarihini İstanbul saatinde gösterir", async () => {
    mockApi.mockResolvedValue({
      ...listResponse,
      alerts: [{ ...sampleAlert, detected_at: "2026-10-12T21:30:05+00:00" }],
    })
    render(<AlertsPage />)
    expect(await screen.findByText("00:30:05")).toBeInTheDocument()
    await userEvent.click(screen.getByText("Ali Yılmaz → Ayşe Demir"))
    expect(screen.getByText("13.10.2026 00:30")).toBeInTheDocument()
  })

  it("ML alarmının detayında alarm anındaki model değerlendirmesini gösterir", async () => {
    mockApi.mockResolvedValue({
      ...listResponse,
      alerts: [{ ...sampleAlert, fraud_type: "ml_model", evidence: [mlEvidence] }],
    })
    render(<AlertsPage />)
    await userEvent.click(await screen.findByText("Ali Yılmaz → Ayşe Demir"))

    const section = screen.getByRole("region", { name: "Model değerlendirmesi" })
    expect(section).toHaveTextContent("fraud-lgbm-20261105-a1b2c3d")
    expect(section).toHaveTextContent("Skor eşiğin üstünde")
    expect(screen.getAllByText("ML Model").length).toBeGreaterThan(0)
    // Açıklama evidence'tan okunur; aktif model ucu çağrılmaz.
    expect(mockApi).not.toHaveBeenCalledWith(config.endpoints.modelInfo)
  })

  it("WebSocket'ten gelen ML alarmını adları, para birimi ve model değerlendirmesiyle gösterir", async () => {
    mockApi.mockResolvedValue(emptyResponse)
    const view = render(<AlertsPage />)
    await screen.findByText("Alarm bulunamadı")
    mocks.wsAlerts = [
      {
        ...sampleAlert,
        alert_id: "alert-ws",
        fraud_type: "ml_model",
        severity: "critical",
        sender_name: "Canlı Gönderen",
        receiver_name: "Canlı Alıcı",
        amount: 7000,
        currency: "GBP",
        evidence: [mlEvidence],
      },
    ]
    view.rerender(<AlertsPage />)

    await waitFor(() => expect(screen.getByText("1 toplam")).toBeInTheDocument())
    const row = await screen.findByText("Canlı Gönderen → Canlı Alıcı")
    expect(row.parentElement).toHaveTextContent("7.000 GBP")
    await userEvent.setup().click(row)
    const section = await screen.findByRole("region", { name: "Model değerlendirmesi" })
    expect(section).toHaveTextContent("fraud-lgbm-20261105-a1b2c3d")
    expect(section).not.toHaveTextContent("kaydedilmeden önce")
  })

  it("metadata'sız eski ML alarmında durum mesajı, kural alarmında bölüm yok", async () => {
    mockApi.mockResolvedValue({
      ...listResponse,
      total: 2,
      alerts: [
        { ...sampleAlert, fraud_type: "ml_ensemble", evidence: [legacyEnsembleEvidence] },
        { ...sampleAlert, alert_id: "alert-2", sender_name: "Can Kaya" },
      ],
    })
    render(<AlertsPage />)
    const user = userEvent.setup()
    await user.click(await screen.findByText("Ali Yılmaz → Ayşe Demir"))
    expect(screen.getByRole("region", { name: "Model değerlendirmesi" })).toHaveTextContent(
      "model metadata'sı kaydedilmeden önce üretildi",
    )
    await user.click(screen.getByText("Can Kaya → Ayşe Demir"))
    expect(screen.queryByRole("region", { name: "Model değerlendirmesi" })).toBeNull()
  })

  it("alarm listesini yükler ve toplam sayısını gösterir", async () => {
    mockApi.mockResolvedValue(listResponse)
    render(<AlertsPage />)

    expect(await screen.findByText("Ali Yılmaz → Ayşe Demir")).toBeInTheDocument()
    expect(screen.getByText("1 toplam")).toBeInTheDocument()
    expect(mockApi).toHaveBeenCalledWith(
      expect.stringContaining(config.endpoints.alerts)
    )
  })

  it("hata durumunda mesaj gösterir ve tekrar deneme listeyi yükler", async () => {
    mockApi.mockRejectedValueOnce(new ApiError(0, "Network error"))
    render(<AlertsPage />)

    const alertBox = await screen.findByRole("alert")
    expect(alertBox).toHaveTextContent("Sunucuya ulaşılamıyor. Bağlantınızı kontrol edin.")

    mockApi.mockResolvedValue(listResponse)
    const user = userEvent.setup()
    await user.click(screen.getByRole("button", { name: "Tekrar dene" }))

    expect(await screen.findByText("Ali Yılmaz → Ayşe Demir")).toBeInTheDocument()
  })

  it("boş liste durumunda mesaj gösterir", async () => {
    mockApi.mockResolvedValue(emptyResponse)
    render(<AlertsPage />)

    expect(await screen.findByText("Alarm bulunamadı")).toBeInTheDocument()
  })

  it("viewer için yazma butonlarını göstermez", async () => {
    mocks.user = viewer
    mockApi.mockResolvedValue(listResponse)
    render(<AlertsPage />)

    const row = await screen.findByText("Ali Yılmaz → Ayşe Demir")
    const user = userEvent.setup()
    await user.click(row)

    expect(await screen.findByText("Alarm Detayı")).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Reddet (False Positive)" })).toBeNull()
    expect(screen.queryByRole("button", { name: "Vaka Oluştur" })).toBeNull()
  })

  it("alarmdaki hesaplardan ağ grafiğine gidilir; IBAN olmayan değere bağlantı verilmez", async () => {
    mocks.user = viewer
    mockApi.mockResolvedValue({ ...listResponse, alerts: [{ ...sampleAlert, receiver_iban: "8000A1" }] })
    render(<AlertsPage />)
    await userEvent.setup().click(await screen.findByText("Ali Yılmaz → Ayşe Demir"))
    const links = screen.getAllByRole("link", { name: /ağ grafiğinde aç/ })
    expect(links).toHaveLength(1)
    expect(links[0]).toHaveAttribute("href", `/graph?iban=${sampleAlert.sender_iban}`)
    expect(screen.getByText("8000A1")).toBeInTheDocument()
  })

  it("analyst alarmı reddettiğinde satır güncellenir", async () => {
    mocks.user = analyst
    mockApi.mockResolvedValue(listResponse)
    render(<AlertsPage />)

    const row = await screen.findByText("Ali Yılmaz → Ayşe Demir")
    const user = userEvent.setup()
    await user.click(row)

    mockApi.mockResolvedValue({ ...sampleAlert, ...dismissal })
    await user.type(screen.getByLabelText("Reddetme nedeni (isteğe bağlı)"), " Maaş & prim ")
    await user.click(screen.getByRole("button", { name: "Reddet (False Positive)" }))

    await waitFor(() => {
      expect(mockApi).toHaveBeenLastCalledWith(
        config.endpoints.alertDismiss("alert-1"),
        { method: "POST", body: JSON.stringify({ reason: "Maaş & prim" }) }
      )
    })
    expect(await screen.findByText("(Reddedildi)")).toBeInTheDocument()
    expect(screen.getByText(/^analyst · 15\.01\.2026/)).toBeInTheDocument()
    expect(screen.getByText("Maaş & prim")).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Reddet (False Positive)" })).toBeNull()
  })

  it("neden yazılmadan da reddedilir; başarısız olursa hata görünür ve yeniden denenir", async () => {
    mocks.user = analyst
    mockApi.mockResolvedValueOnce(listResponse)
    render(<AlertsPage />)
    const user = userEvent.setup()
    await user.click(await screen.findByText("Ali Yılmaz → Ayşe Demir"))
    mockApi.mockRejectedValueOnce(new ApiError(0, "Network error"))
    await user.click(screen.getByRole("button", { name: "Reddet (False Positive)" }))
    expect(await screen.findByRole("alert")).toBeInTheDocument()

    mockApi.mockResolvedValueOnce({ ...sampleAlert, ...dismissal, dismissed_reason: null })
    await user.click(screen.getByRole("button", { name: "Reddet (False Positive)" }))
    expect(await screen.findByText("(Reddedildi)")).toBeInTheDocument()
    expect(mockApi).toHaveBeenLastCalledWith(config.endpoints.alertDismiss("alert-1"), {
      method: "POST", body: JSON.stringify({ reason: null }),
    })
  })

  it("viewer reddedilmiş alarmda kimin, ne zaman, neden reddettiğini görür", async () => {
    mocks.user = viewer
    mockApi.mockResolvedValue({ ...listResponse, alerts: [{ ...sampleAlert, ...dismissal }] })
    render(<AlertsPage />)
    await userEvent.setup().click(await screen.findByText("Ali Yılmaz → Ayşe Demir"))
    expect(screen.getByText(/^analyst · 15\.01\.2026/)).toBeInTheDocument()
    expect(screen.getByText("Maaş & prim")).toBeInTheDocument()
  })
})

describe("Canlı alarmlar", () => {
  const live = (n: number, severity = "high") => ({
    ...sampleAlert,
    alert_id: `live-${n}`,
    severity,
    sender_name: `Canlı ${n}`,
  })

  /** Opens the page on `listResponse` and returns a way to deliver live alerts. */
  async function openPage(response = listResponse) {
    mockApi.mockResolvedValue(response)
    const view = render(<AlertsPage />)
    await screen.findByText(`${response.total} toplam`)
    return {
      user: userEvent.setup(),
      deliver: (...alerts: ReturnType<typeof live>[]) => {
        mocks.wsAlerts = [...alerts, ...mocks.wsAlerts].slice(0, config.ui.maxAlertsInFeed)
        view.rerender(<AlertsPage />)
      },
      connect: (connected: boolean) => {
        mocks.isConnected = connected
        view.rerender(<AlertsPage />)
      },
    }
  }

  it("bir sayfadan çok canlı alarm sayfayı kilitlemez; liste yeniden yüklenir", async () => {
    const { deliver } = await openPage()
    mockApi.mockResolvedValue({ ...listResponse, total: 26 })
    deliver(...Array.from({ length: 25 }, (_, n) => live(25 - n)))
    expect(screen.getByText("Canlı 25 → Ayşe Demir")).toBeInTheDocument()

    expect(await screen.findByText("26 toplam", {}, { timeout: 2000 })).toBeInTheDocument()
    await new Promise((resolve) => setTimeout(resolve, 1200))
    expect(mockApi).toHaveBeenCalledTimes(2)
  })

  it.each(["istek sürerken", "yanıttan hemen sonra"])(
    "2. sayfada, toplamın zaten içerdiği alarm %s gelince iki kez sayılmaz",
    async (when) => {
      const { user, deliver } = await openPage({ ...listResponse, total: 40 })
      let answer: (value: unknown) => void = () => {}
      mockApi.mockReturnValueOnce(new Promise((resolve) => { answer = resolve }))
      mockApi.mockResolvedValue({ ...listResponse, page: 2, total: 41 })
      await user.click(screen.getByRole("button", { name: "Sonraki" }))

      if (when === "istek sürerken") deliver(live(1))
      await act(async () => answer({ ...listResponse, page: 2, total: 41 }))
      if (when !== "istek sürerken") deliver(live(1))
      expect(screen.getByText("41 toplam")).toBeInTheDocument()

      // The page settles with one more request.
      await waitFor(() => expect(mockApi).toHaveBeenCalledTimes(3), { timeout: 2000 })
      await new Promise((resolve) => setTimeout(resolve, 1200))
      expect(screen.getByText("41 toplam")).toBeInTheDocument()
      expect(mockApi).toHaveBeenCalledTimes(3)
    }
  )

  it("filtreye uymayan canlı alarmı listeye ve toplama eklemez", async () => {
    const { user, deliver } = await openPage()
    await user.selectOptions(screen.getByLabelText("Seviye filtresi"), "critical")
    await waitFor(() => expect(mockApi).toHaveBeenCalledTimes(2))
    deliver(live(1, "low"), live(2, "critical"))

    expect(await screen.findByText("Canlı 2 → Ayşe Demir")).toBeInTheDocument()
    expect(screen.queryByText("Canlı 1 → Ayşe Demir")).toBeNull()
    expect(screen.getByText("2 toplam")).toBeInTheDocument()
  })

  it("bağlantı koptuktan sonra geri gelince listeyi yeniden yükler", async () => {
    const { connect } = await openPage()
    connect(true)
    connect(false)
    expect(mockApi).toHaveBeenCalledTimes(1)
    mockApi.mockResolvedValue({ ...listResponse, total: 5 })
    connect(true)
    expect(await screen.findByText("5 toplam")).toBeInTheDocument()
  })

  it("önceki filtrenin geç gelen yanıtı yeni listeyi değiştirmez", async () => {
    const { user } = await openPage()
    let answerLate: (value: unknown) => void = () => {}
    mockApi.mockReturnValueOnce(new Promise((resolve) => { answerLate = resolve }))
    await user.selectOptions(screen.getByLabelText("Seviye filtresi"), "low")
    mockApi.mockResolvedValue({ ...listResponse, total: 7 })
    await user.selectOptions(screen.getByLabelText("Seviye filtresi"), "critical")
    await screen.findByText("7 toplam")
    await act(async () => answerLate({ ...listResponse, total: 3 }))
    expect(screen.getByText("7 toplam")).toBeInTheDocument()
  })

  it("canlı gelen alarm reddedilince satırı güncellenir", async () => {
    mocks.user = analyst
    const { user, deliver } = await openPage()
    deliver(live(1))
    await user.click(await screen.findByText("Canlı 1 → Ayşe Demir"))
    mockApi.mockResolvedValue({ ...live(1), ...dismissal })
    await user.click(screen.getByRole("button", { name: "Reddet (False Positive)" }))
    expect(await screen.findByText("(Reddedildi)")).toBeInTheDocument()
  })

  it("açık alarmları süzer; reddedilen alarm listeden çıkar, sayfa boşalınca öncekine dönülür", async () => {
    mocks.user = analyst
    const stored = Array.from({ length: 21 }, (_, n) => ({
      ...sampleAlert, alert_id: `alert-${n}`, sender_name: `Gönderen ${n}`, is_dismissed: false,
    }))
    mockApi.mockImplementation(async (endpoint, options) => {
      if (options?.method === "POST") {
        stored[20].is_dismissed = true
        return stored[20]
      }
      const params = new URL(endpoint, "http://x").searchParams
      const wanted = params.get("is_dismissed")
      const found = stored.filter((a) => !wanted || String(a.is_dismissed) === wanted)
      const start = (Number(params.get("page")) - 1) * 20
      return { total: found.length, page: 1, page_size: 20, alerts: found.slice(start, start + 20) }
    })
    render(<AlertsPage />)
    const user = userEvent.setup()
    await screen.findByText("21 toplam")
    await user.selectOptions(screen.getByLabelText("Durum filtresi"), "Açık")
    await waitFor(() => expect(mockApi.mock.lastCall![0]).toContain("is_dismissed=false"))
    await user.click(await screen.findByRole("button", { name: "Sonraki" }))
    await user.click(await screen.findByText("Gönderen 20 → Ayşe Demir"))
    await user.click(screen.getByRole("button", { name: "Reddet (False Positive)" }))

    expect(await screen.findByText("20 toplam", undefined, { timeout: 3000 })).toBeInTheDocument()
    expect(await screen.findByText("Gönderen 0 → Ayşe Demir")).toBeInTheDocument()
    expect(screen.getByText("Alarm Detayı")).toBeInTheDocument()

    await user.selectOptions(screen.getByLabelText("Durum filtresi"), "Reddedilmiş")
    expect(await screen.findByText("1 toplam")).toBeInTheDocument()
    expect(screen.getByRole("button", { name: /Gönderen 20 →/ })).toBeInTheDocument()
  })

  it("reddedilmiş alarmlar süzülürken yeni alarm listeye girmez", async () => {
    const { user, deliver } = await openPage()
    await user.selectOptions(screen.getByLabelText("Durum filtresi"), "Reddedilmiş")
    await waitFor(() => expect(mockApi.mock.lastCall![0]).toContain("is_dismissed=true"))
    deliver(live(1))
    expect(screen.queryByText("Canlı 1 → Ayşe Demir")).toBeNull()
  })

  it("IBAN ile arar; yalnız eşleşen canlı alarm gelir, kutu boşalınca arama kalkar", async () => {
    const { user, deliver } = await openPage()
    const box = screen.getByRole("searchbox", { name: "Alarm, işlem veya IBAN ara" })
    await user.type(box, "tr11 1111 1111 1111 1111 1111 11{Enter}")
    await waitFor(() => expect(mockApi.mock.lastCall![0]).toContain("search=tr11+1111"))
    deliver({ ...live(1), sender_iban: "TR999" }, live(2))
    expect(await screen.findByText("Canlı 2 → Ayşe Demir")).toBeInTheDocument()
    expect(screen.queryByText("Canlı 1 → Ayşe Demir")).toBeNull()
    await user.clear(box)
    await waitFor(() => expect(mockApi.mock.lastCall![0]).not.toContain("search="))
  })
})
