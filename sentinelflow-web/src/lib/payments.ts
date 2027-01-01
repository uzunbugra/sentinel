import { apiRequest } from "./auth"
import { config } from "./config"

// Stored payments of an account (src/sentinelflow/api/routes/payments.py).
// They come from PostgreSQL, so they are there without Neo4j.

export interface Payment {
  transaction_id: string
  timestamp: string
  sender_iban: string
  sender_name: string
  receiver_iban: string
  receiver_name: string
  amount: number
  currency: string
  /** null when no model scored the payment */
  fraud_score: number | null
  is_fraud: boolean
}

export interface AccountPayments {
  items: Payment[]
  has_more: boolean
}

export function fetchAccountPayments(iban: string, limit = 20): Promise<AccountPayments> {
  const params = new URLSearchParams({ iban, limit: String(limit) })
  return apiRequest<AccountPayments>(`${config.endpoints.transactions}?${params}`)
}
