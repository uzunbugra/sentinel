import { apiRequest, ApiError } from "./auth"
import { config } from "./config"

// Graph endpoints (SF-520), backed by Neo4j (src/sentinelflow/api/routes/graph.py).
// Without Neo4j all of them answer 503.

export interface GraphNode {
  id: string
  label: string
  group: number
  amount_total?: number
  amounts_by_currency?: Record<string, number>
  tx_count?: number
  city?: string | null
  is_fraud?: boolean
}

export interface GraphEdge {
  source: string
  target: string
  amount: number
  currency?: string
  timestamp?: string
  color?: string
  is_fraud?: boolean
}

export interface GraphData {
  nodes: GraphNode[]
  links: GraphEdge[]
  metadata?: Record<string, unknown>
}

export interface FraudRing {
  ring_id: string
  accounts: string[]
  total_amount: number
  amounts_by_currency: Record<string, number>
  transaction_count: number
  detected_at: string
  severity: string
}

export type GraphOverview =
  /** `rings` is null when only the ring search failed, e.g. took too long (504). */
  | { kind: "ok"; data: GraphData; rings: FraudRing[] | null }
  | { kind: "unavailable" }

export type AccountNetwork =
  | { kind: "ok"; data: GraphData }
  | { kind: "not_found" }
  | { kind: "unavailable" }

const isUnavailable = (err: unknown) => err instanceof ApiError && err.status === 503

export async function fetchGraphOverview(hours = 24, limit = 100): Promise<GraphOverview> {
  const params = new URLSearchParams({ limit: String(limit), hours: String(hours) })
  try {
    const data = await apiRequest<GraphData>(`${config.endpoints.graphData}?${params}`)
    const rings = await apiRequest<FraudRing[]>(config.endpoints.graphRings).catch((err) => {
      if (err instanceof ApiError && err.status === 504) return null
      throw err
    })
    return { kind: "ok", data, rings }
  } catch (err) {
    if (isUnavailable(err)) return { kind: "unavailable" }
    throw err
  }
}

export async function fetchAccountNetwork(iban: string, depth = 2): Promise<AccountNetwork> {
  const params = new URLSearchParams({ depth: String(depth) })
  try {
    const data = await apiRequest<GraphData>(
      `${config.endpoints.graphAccount(encodeURIComponent(iban.trim()))}?${params}`,
    )
    return { kind: "ok", data }
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) return { kind: "not_found" }
    if (isUnavailable(err)) return { kind: "unavailable" }
    throw err
  }
}

/** A ring path repeats its first account at the end; list each account once. */
export function ringAccounts(ring: FraudRing): string[] {
  return Array.from(new Set(ring.accounts))
}

export function shortIban(iban: string): string {
  return iban.length > 14 ? `${iban.slice(0, 8)}…${iban.slice(-4)}` : iban
}

export function validateIban(iban: string): string | null {
  return /^[A-Z]{2}[0-9A-Z]{13,32}$/.test(iban.trim()) ? null : "Geçerli bir IBAN girin (ör. TR…)."
}
