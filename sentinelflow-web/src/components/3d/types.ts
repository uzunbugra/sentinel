export interface Alert3D {
  alert_id: string
  fraud_type: string
  severity: "critical" | "high" | "medium" | "low" | string
  description: string
  amount: number
  currency?: string
  detected_at: string
  is_dismissed?: boolean
  case_id?: string | null
  title?: string
  confidence?: number
  sender_iban?: string
  receiver_iban?: string
  transaction_id?: string
  sender_city?: string
  receiver_city?: string
  sender_name?: string
  receiver_name?: string
}
