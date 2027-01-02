import { apiRequest } from "./auth"
import type { Case } from "./cases"
import { config } from "./config"
import { formatDateTime } from "./datetime"
import { fraudTypeLabel } from "./fraud-types"
import { severityLabel } from "./severity"
import { statusConfig } from "@/components/cases/case-labels"

// The alert and case lists as a CSV file that a Turkish Excel opens with a double click:
// `;` between the columns, a comma in decimals, and a BOM for the Turkish letters.

type Cell = string | number | boolean | null | undefined
type Columns<T> = [header: string, value: (row: T) => Cell][]

interface AlertRow {
  alert_id: string
  detected_at: string
  fraud_type: string
  severity: string
  confidence: number
  amount: number
  currency: string
  sender_name: string
  sender_iban: string
  receiver_name: string
  receiver_iban: string
  transaction_id: string
  case_id: string | null
  is_dismissed: boolean
  description: string
}

const time = (iso: string | null) => (iso ? formatDateTime(iso) : "")

const alertColumns: Columns<AlertRow> = [
  ["Alarm", (a) => a.alert_id],
  ["Zaman", (a) => time(a.detected_at)],
  ["Tip", (a) => fraudTypeLabel(a.fraud_type)],
  ["Seviye", (a) => severityLabel(a.severity)],
  ["Güven", (a) => a.confidence],
  ["Tutar", (a) => a.amount],
  ["Para birimi", (a) => a.currency],
  ["Gönderen", (a) => a.sender_name],
  ["Gönderen IBAN", (a) => a.sender_iban],
  ["Alıcı", (a) => a.receiver_name],
  ["Alıcı IBAN", (a) => a.receiver_iban],
  ["İşlem", (a) => a.transaction_id],
  ["Vaka", (a) => a.case_id],
  ["Kapatıldı", (a) => a.is_dismissed],
  ["Açıklama", (a) => a.description],
]

// No total amount: the alerts of a case can have different currencies.
const caseColumns: Columns<Case> = [
  ["Vaka", (c) => c.case_id],
  ["Başlık", (c) => c.title],
  ["Durum", (c) => statusConfig[c.status]?.label ?? c.status],
  ["Öncelik", (c) => c.priority],
  ["Alarm sayısı", (c) => c.alert_count],
  ["Atanan", (c) => c.assigned_to],
  ["Takım", (c) => c.assigned_team],
  ["Açılış", (c) => time(c.created_at)],
  ["SLA bitişi", (c) => time(c.sla_due_at)],
  ["SLA ihlali", (c) => c.sla_breached],
  ["Çözüm zamanı", (c) => time(c.resolved_at)],
  ["Çözüm", (c) => c.resolution],
]

// Names and descriptions come from the payer, and Excel runs "=..." as a formula.
// https://owasp.org/www-community/attacks/CSV_Injection: also the full-width signs, and
// a tab in the quoted cell, because Excel drops a leading "'" when it saves the file.
const FORMULA = /^\s*[=+\-@＝＋－＠]|^[\t\r\n]/

function cellText(value: Cell): string {
  if (value === null || value === undefined) return ""
  if (typeof value === "boolean") return value ? "Evet" : "Hayır"
  if (typeof value === "number") return String(value).replace(".", ",")
  // Always in quotes: a ";" or a line break in the text must not start a new cell.
  return `"${FORMULA.test(value) ? "\t" : ""}${value.replaceAll('"', '""')}"`
}

export function toCsv<T>(columns: Columns<T>, rows: T[]): string {
  const lines = [columns.map(([header]) => header), ...rows.map((row) => columns.map(([, value]) => cellText(value(row))))]
  return "\uFEFF" + lines.map((line) => line.join(";") + "\r\n").join("")
}

export const MAX_CSV_ROWS = 5000
const PAGE_SIZE = 100

/** Every row that matches the filters, newest first, up to MAX_CSV_ROWS. */
async function fetchRows<T>(
  endpoint: string,
  list: string,
  id: (row: T) => string,
  filters: Record<string, string | null>,
): Promise<{ rows: T[]; total: number }> {
  const params = new URLSearchParams({ page_size: String(PAGE_SIZE) })
  for (const [name, value] of Object.entries(filters)) if (value) params.set(name, value)

  // By id: a new alert moves the others to later pages, so one can come twice.
  const rows = new Map<string, T>()
  let total = 0
  for (let page = 1; page <= MAX_CSV_ROWS / PAGE_SIZE; page++) {
    params.set("page", String(page))
    const data = await apiRequest<{ total: number } & Record<string, unknown>>(`${endpoint}?${params}`)
    for (const row of data[list] as T[]) rows.set(id(row), row)
    total = data.total
    if (page * PAGE_SIZE >= total) break
  }
  return { rows: [...rows.values()], total }
}

export type CsvList = "alerts" | "cases"

export async function listAsCsv(
  list: CsvList,
  filters: Record<string, string | null>,
): Promise<{ text: string; count: number; total: number }> {
  if (list === "alerts") {
    const { rows, total } = await fetchRows<AlertRow>(config.endpoints.alerts, list, (a) => a.alert_id, filters)
    return { text: toCsv(alertColumns, rows), count: rows.length, total }
  }
  const { rows, total } = await fetchRows<Case>(config.endpoints.cases, list, (c) => c.case_id, filters)
  return { text: toCsv(caseColumns, rows), count: rows.length, total }
}
