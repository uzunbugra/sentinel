import { beforeEach, describe, expect, it, vi } from "vitest"
import userEvent from "@testing-library/user-event"
import { act, render, screen, within } from "@testing-library/react"
import type { User } from "@/lib/auth"
import type { GraphData } from "@/lib/graph"

const mocks = vi.hoisted(() => ({ user: null as User | null, query: "" }))
vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams(mocks.query) }))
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
vi.mock("@/components/graph/account-payments", () => ({
  AccountPayments: ({ iban }: { iban: string }) => <p>{iban} işlemleri</p>,
}))
// The force graph needs a canvas; the page test only checks what it is given.
vi.mock("@/components/dashboard/network-graph", () => ({
  NetworkGraph: ({ data, title }: { data: GraphData; title?: string }) => (
    <div data-testid="network-graph" aria-label={title}>
      {data.nodes.length} düğüm
    </div>
  ),
}))

import { apiRequest, ApiError } from "@/lib/auth"
import { config } from "@/lib/config"
import { realGraph, ring, RING_A, RING_B } from "@/test/graph-fixtures"
import GraphPage from "./page"

const mockApi = vi.mocked(apiRequest)
const neo4jDown = new ApiError(503, "Graph database not available")

beforeEach(() => {
  mocks.query = ""
  mocks.user = {
    user_id: "u1",
    username: "viewer",
    email: "viewer@example.com",
    full_name: "Demo viewer",
    role: "viewer",
    is_active: true,
    created_at: "2026-01-01T00:00:00Z",
  }
  mockApi.mockReset()
})

describe("GraphPage", () => {
  it("says Neo4j is not running instead of drawing a graph", async () => {
    mockApi.mockRejectedValueOnce(neo4jDown)
    render(<GraphPage />)
    expect(await screen.findByText(/Neo4j\) bu ortamda çalışmıyor/)).toBeInTheDocument()
    expect(screen.queryByTestId("network-graph")).not.toBeInTheDocument()
    expect(mockApi).toHaveBeenCalledTimes(1)
  })

  it("shows the graph and rings to a viewer, and opens a ring account", async () => {
    mockApi.mockResolvedValueOnce(realGraph).mockResolvedValueOnce([ring])
    render(<GraphPage />)
    expect(await screen.findByLabelText("İşlem ağı (son 24 saat)")).toHaveTextContent("3 düğüm")
    const item = screen.getByRole("listitem", { name: "RING-0001" })
    expect(item).toHaveTextContent("toplam 29.500 TRY + 14.000 USD")
    expect(item).toHaveTextContent("Kritik")
    expect(within(item).getAllByRole("button")).toHaveLength(3)

    mockApi.mockResolvedValueOnce(realGraph)
    await userEvent.click(within(item).getByRole("button", { name: `${RING_B} komşuluğunu göster` }))
    expect(await screen.findByTestId("account-summary")).toHaveTextContent("3 hesap, 3 işlem")
    expect(mockApi.mock.calls[2][0]).toContain(`/graph/account/${RING_B}?depth=2`)
    expect(screen.getByLabelText("IBAN")).toHaveValue(RING_B)
  })

  it("shows the graph when the ring search took too long", async () => {
    mockApi
      .mockResolvedValueOnce(realGraph)
      .mockRejectedValueOnce(new ApiError(504, "Graph query took too long"))
    render(<GraphPage />)
    expect(await screen.findByTestId("network-graph")).toBeInTheDocument()
    expect(screen.getByRole("alert")).toHaveTextContent("zamanında bitmedi")
    expect(screen.queryByText("Döngüsel transfer bulunmadı.")).not.toBeInTheDocument()
  })

  it("shows empty states when there is no traffic", async () => {
    mockApi.mockResolvedValueOnce({ nodes: [], links: [] }).mockResolvedValueOnce([])
    render(<GraphPage />)
    expect(await screen.findByText("Son 24 saatte grafikte işlem yok.")).toBeInTheDocument()
    expect(screen.getByText("Döngüsel transfer bulunmadı.")).toBeInTheDocument()
  })

  it("opens the account named in the address", async () => {
    mocks.query = `iban=${RING_B}`
    mockApi.mockImplementation(async (endpoint) => endpoint.includes("/rings") ? [ring] : realGraph)
    render(<GraphPage />)
    expect(await screen.findByTestId("account-summary")).toHaveTextContent(RING_B)
    expect(mockApi.mock.calls.filter(([url]) => url.includes("/graph/account/"))).toHaveLength(1)
  })

  it("does not ask the API for a broken IBAN in the address", async () => {
    mocks.query = "iban=abc"
    mockApi.mockRejectedValueOnce(neo4jDown)
    render(<GraphPage />)
    expect(await screen.findByText(/Geçerli bir IBAN/)).toBeInTheDocument()
    expect(mockApi).toHaveBeenCalledTimes(1)
  })

  it("validates the IBAN before calling the API", async () => {
    mockApi.mockRejectedValueOnce(neo4jDown)
    render(<GraphPage />)
    await screen.findByText(/çalışmıyor/)
    await userEvent.type(screen.getByLabelText("IBAN"), "abc")
    await userEvent.click(screen.getByRole("button", { name: "Göster" }))
    expect(screen.getByRole("alert")).toHaveTextContent(/Geçerli bir IBAN/)
    expect(mockApi).toHaveBeenCalledTimes(1)
  })

  it("accepts an IBAN in groups of four", async () => {
    mockApi.mockRejectedValueOnce(neo4jDown)
    render(<GraphPage />)
    await screen.findByText(/çalışmıyor/)
    await userEvent.type(screen.getByLabelText("IBAN"), ` ${RING_B.replace(/(.{4})/g, "$1 ")}`)
    mockApi.mockResolvedValueOnce(realGraph)
    await userEvent.click(screen.getByRole("button", { name: "Göster" }))
    expect(await screen.findByTestId("account-summary")).toHaveTextContent(RING_B)
    expect(mockApi.mock.lastCall![0]).toContain(`/graph/account/${RING_B}?`)
  })

  it("keeps the account opened last when an earlier one answers late", async () => {
    mockApi.mockResolvedValueOnce(realGraph).mockResolvedValueOnce([ring])
    render(<GraphPage />)
    const open = async (iban: string) =>
      userEvent.click(await screen.findByRole("button", { name: `${iban} komşuluğunu göster` }))
    let answerFirst!: (value: unknown) => void
    mockApi.mockReturnValueOnce(new Promise((done) => { answerFirst = done }))
    await open(RING_A)
    mockApi.mockResolvedValueOnce(realGraph)
    await open(RING_B)
    expect(await screen.findByTestId("account-summary")).toHaveTextContent(RING_B)
    await act(async () => { answerFirst({ nodes: [], links: [] }) })
    expect(screen.getByTestId("account-summary")).toHaveTextContent(`${RING_B}: 3 hesap`)
  })

  it("explains a missing account and a stopped graph database", async () => {
    mockApi.mockRejectedValueOnce(neo4jDown)
    render(<GraphPage />)
    await screen.findByText(/çalışmıyor/)
    await userEvent.type(screen.getByLabelText("IBAN"), RING_B)

    mockApi.mockRejectedValueOnce(new ApiError(404, "Account not found"))
    await userEvent.click(screen.getByRole("button", { name: "Göster" }))
    expect(await screen.findByText(`${RING_B} için grafikte işlem bulunamadı.`)).toBeInTheDocument()

    mockApi.mockRejectedValueOnce(neo4jDown)
    await userEvent.click(screen.getByRole("button", { name: "Göster" }))
    expect(await screen.findByText(/hesap komşuluğu gösterilemiyor/)).toBeInTheDocument()
    expect(screen.getByText(`${RING_B} işlemleri`)).toBeInTheDocument()
  })

  it("shows a readable error when the overview fails", async () => {
    mockApi.mockRejectedValueOnce(new ApiError(403, "Forbidden"))
    render(<GraphPage />)
    expect(await screen.findByText("Bu işlem için yetkiniz yok.")).toBeInTheDocument()
  })

  it("is switched off by NEXT_PUBLIC_ENABLE_NETWORK_GRAPH=false", () => {
    const features = config.features as { enableNetworkGraph: boolean }
    features.enableNetworkGraph = false
    try {
      render(<GraphPage />)
      expect(screen.getByText("Ağ grafiği bu kurulumda kapalı.")).toBeInTheDocument()
      expect(mockApi).not.toHaveBeenCalled()
    } finally {
      features.enableNetworkGraph = true
    }
  })
})
