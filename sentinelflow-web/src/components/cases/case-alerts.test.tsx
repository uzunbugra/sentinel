import { beforeEach, describe, expect, it, vi } from "vitest"
import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { apiRequest } from "@/lib/auth"
import { fraudTypeLabel } from "@/lib/fraud-types"
import { mlEvidence } from "@/test/ml-fixtures"
import { CaseAlerts } from "./case-alerts"

vi.mock("@/lib/auth", async (original) => ({ ...(await original()), apiRequest: vi.fn() }))
const mockApi = vi.mocked(apiRequest)
beforeEach(() => {
  mockApi.mockReset()
})

describe("Vaka bağlı alarmlar", () => {
  it("backend başlığı yerine Türkçe alarm tipini gösterir", async () => {
    mockApi.mockResolvedValue({
      alert_id: "ALERT-001",
      fraud_type: "circular_ring",
      title: "Circular Ring Detected",
      severity: "critical",
      amount: 25000,
      currency: "TRY",
    })
    render(<CaseAlerts alertIds={["ALERT-001"]} />)

    expect(await screen.findByText("Döngüsel Transfer")).toBeInTheDocument()
    expect(screen.queryByText("Circular Ring Detected")).not.toBeInTheDocument()
    expect(mockApi).toHaveBeenCalledWith("/api/v1/alerts/ALERT-001")
  })

  it("alarmın taraflarını, zamanını ve model skorunu vakadan çıkmadan gösterir", async () => {
    mockApi.mockResolvedValue({
      alert_id: "ALERT-001",
      fraud_type: "ml_model",
      severity: "high",
      confidence: 0.875,
      amount: 25000,
      currency: "TRY",
      transaction_id: "TX-1",
      sender_name: "Ali Yılmaz",
      sender_iban: "TR11",
      sender_city: "",
      receiver_name: "Ayşe Demir",
      receiver_iban: "TR22",
      receiver_city: "Ankara",
      description: "Skor eşiği aştı",
      detected_at: "2026-01-15T10:30:00Z",
      evidence: [mlEvidence],
    })
    render(<CaseAlerts alertIds={["ALERT-001"]} />)
    const button = await screen.findByRole("button", { name: "ALERT-001 ayrıntıları göster", expanded: false })
    expect(screen.queryByText("Ali Yılmaz · TR11")).toBeNull()

    await userEvent.click(button)
    for (const text of ["Ali Yılmaz · TR11", "Ayşe Demir · TR22 · Ankara", "87.5%", "TX-1", "Skor eşiği aştı"]) {
      expect(screen.getByText(text)).toBeInTheDocument()
    }
    expect(screen.getByText(/^15\.01\.2026/)).toBeInTheDocument()
    expect(screen.getByRole("region", { name: "Model değerlendirmesi" })).toBeInTheDocument()

    await userEvent.click(button)
    expect(screen.queryByText("TX-1")).toBeNull()
  })
})

describe("fraudTypeLabel", () => {
  it("bilinmeyen tipi olduğu gibi, boş tipi açıklamayla döndürür", () => {
    expect(fraudTypeLabel("ml_model")).toBe("ML Model")
    expect(fraudTypeLabel("new_engine")).toBe("new_engine")
    expect(fraudTypeLabel(undefined)).toBe("Bilinmeyen tip")
  })
})
