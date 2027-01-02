import { beforeEach, describe, expect, it, vi } from "vitest"
import userEvent from "@testing-library/user-event"
import { act, render, screen, within } from "@testing-library/react"

vi.mock("@/lib/auth", async (orig) => ({ ...(await orig()), apiRequest: vi.fn() }))

import { apiRequest, ApiError } from "@/lib/auth"
import type { Payment } from "@/lib/payments"
import { RING_A, RING_B, RING_C } from "@/test/graph-fixtures"
import { AccountPayments } from "./account-payments"

const mockApi = vi.mocked(apiRequest)
const payment = (fields: Partial<Payment> = {}): Payment => ({
  transaction_id: "T1",
  timestamp: "2026-11-22T10:00:00Z",
  sender_iban: RING_A,
  sender_name: "Ayşe",
  receiver_iban: RING_B,
  receiver_name: "Burak",
  amount: 15000.5,
  currency: "TRY",
  fraud_score: 0.9312,
  is_fraud: true,
  ...fields,
})

beforeEach(() => mockApi.mockReset())

describe("AccountPayments", () => {
  it("does not show a small score as zero", async () => {
    const normal = { is_fraud: false }
    mockApi.mockResolvedValueOnce({
      items: [payment({ ...normal, fraud_score: 0.0002 }), payment({ ...normal, transaction_id: "T2", fraud_score: 0 })],
      has_more: false,
    })
    render(<AccountPayments iban={RING_A} onAccount={vi.fn()} />)
    expect(await screen.findByRole("cell", { name: "< 0,001" })).toBeInTheDocument()
    expect(screen.getByRole("cell", { name: "0" })).toBeInTheDocument()
  })

  it("shows both directions and opens the other account", async () => {
    const incoming = payment({
      transaction_id: "T2", sender_iban: RING_C, sender_name: "Cem", receiver_iban: RING_A,
      currency: "EUR", fraud_score: null, is_fraud: false,
    })
    mockApi.mockResolvedValueOnce({ items: [payment(), incoming], has_more: false })
    const onAccount = vi.fn()
    render(<AccountPayments iban={RING_A} onAccount={onAccount} />)
    const [, out, into] = await screen.findAllByRole("row")
    for (const text of ["22.11.2026 13:00", "Giden", "Burak", "15.000,50 TRY", "0,931 · şüpheli"]) {
      expect(out).toHaveTextContent(text)
    }
    for (const text of ["Gelen", "Cem", "EUR", "skorlanmadı"]) expect(into).toHaveTextContent(text)
    await userEvent.click(within(into).getByRole("button", { name: `${RING_C} hesabını aç` }))
    expect(onAccount).toHaveBeenCalledWith(RING_C)
    expect(mockApi).toHaveBeenCalledWith(`/api/v1/transactions?iban=${RING_A}&limit=20`)
  })

  it("loads more, and says when even that is not all", async () => {
    mockApi.mockResolvedValue({ items: [payment()], has_more: true })
    render(<AccountPayments iban={RING_A} onAccount={vi.fn()} />)
    await userEvent.click(await screen.findByRole("button", { name: "Son 100 işlemi göster" }))
    expect(mockApi.mock.lastCall![0]).toContain("limit=100")
    expect(await screen.findByText(/daha eskileri de var/)).toBeInTheDocument()
  })

  it("never shows the payments of the account before", async () => {
    let answerFirst!: (value: unknown) => void
    mockApi.mockReturnValueOnce(new Promise((done) => { answerFirst = done }))
    const { rerender } = render(<AccountPayments iban={RING_A} onAccount={vi.fn()} />)
    mockApi.mockResolvedValueOnce({ items: [], has_more: false })
    rerender(<AccountPayments iban={RING_C} onAccount={vi.fn()} />)
    expect(await screen.findByText("Bu hesabın kayıtlı işlemi yok.")).toBeInTheDocument()
    await act(async () => { answerFirst({ items: [payment()], has_more: false }) })
    expect(screen.queryByText("Burak")).not.toBeInTheDocument()
  })

  it("can try again after an error", async () => {
    mockApi.mockRejectedValueOnce(new ApiError(500, "x"))
    render(<AccountPayments iban={RING_A} onAccount={vi.fn()} />)
    mockApi.mockResolvedValueOnce({ items: [payment()], has_more: false })
    await userEvent.click(await screen.findByRole("button", { name: "Tekrar dene" }))
    expect(await screen.findByText("Burak")).toBeInTheDocument()
  })
})
