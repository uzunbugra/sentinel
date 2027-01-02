"use client"

import { useEffect, useRef, useState } from "react"
import { ModelEvaluation } from "@/components/alerts/model-evaluation"
import { EmptyState, LoadingState } from "@/components/ui/request-state"
import { formatAmount } from "@/lib/amount"
import { apiRequest } from "@/lib/auth"
import { config } from "@/lib/config"
import { formatDateTime } from "@/lib/datetime"
import { fraudTypeLabel } from "@/lib/fraud-types"
import type { AlertEvidence } from "@/lib/ml"
import { severityLabel } from "@/lib/severity"

interface LinkedAlert {
  alert_id: string
  fraud_type: string
  severity: string
  confidence: number
  amount: number
  currency: string
  transaction_id: string
  sender_name: string
  sender_iban: string
  sender_city: string
  receiver_name: string
  receiver_iban: string
  receiver_city: string
  description: string
  detected_at: string
  evidence?: AlertEvidence[]
}

const STEP = 20

const party = (name: string, iban: string, city: string) => [name, iban, city].filter(Boolean).join(" · ")

function AlertDetails({ alert }: { alert: LinkedAlert }) {
  const rows = [
    ["Gönderen", party(alert.sender_name, alert.sender_iban, alert.sender_city)],
    ["Alıcı", party(alert.receiver_name, alert.receiver_iban, alert.receiver_city)],
    ["Güven skoru", `${(alert.confidence * 100).toFixed(1)}%`],
    ["Tespit zamanı", formatDateTime(alert.detected_at)],
    ["İşlem", alert.transaction_id],
    ["Açıklama", alert.description],
  ].filter(([, value]) => value)

  return (
    <div className="mt-2 space-y-3">
      <dl className="space-y-2">
        {rows.map(([label, value]) => (
          <div key={label}>
            <dt className="text-xs text-zinc-500">{label}</dt>
            <dd className="break-words text-zinc-200">{value}</dd>
          </div>
        ))}
      </dl>
      <ModelEvaluation fraudType={alert.fraud_type} evidence={alert.evidence} />
    </div>
  )
}

export function CaseAlerts({ alertIds }: { alertIds: string[] }) {
  // null: the alert could not be loaded
  const [items, setItems] = useState<Record<string, LinkedAlert | null>>({})
  const [count, setCount] = useState(STEP)
  const [opened, setOpened] = useState<ReadonlySet<string>>(new Set())
  const requested = useRef(new Set<string>())

  // Every PATCH returns a fresh `alert_ids` array; key on its content so that
  // each alert is fetched only once.
  const shown = alertIds.slice(0, count)
  const shownIds = shown.join(",")

  useEffect(() => {
    const missing = shownIds ? shownIds.split(",").filter((id) => !requested.current.has(id)) : []
    if (!missing.length) return
    missing.forEach((id) => requested.current.add(id))
    void Promise.allSettled(missing.map((id) =>
      apiRequest<LinkedAlert>(config.endpoints.alertDetail(id))
    )).then((results) => {
      setItems((prev) => ({
        ...prev,
        ...Object.fromEntries(results.map((result, index) =>
          [missing[index], result.status === "fulfilled" ? result.value : null]
        )),
      }))
    })
  }, [shownIds])

  const loading = shown.some((id) => !(id in items))
  const rest = alertIds.length - shown.length

  return (
    <section aria-labelledby="linked-alerts-title" className="rounded-xl border border-zinc-800 p-4">
      <h2 id="linked-alerts-title" className="text-lg font-semibold text-white">Bağlı alarmlar</h2>
      {alertIds.length === 0 && <EmptyState message="Bağlı alarm yok." />}
      <ul className="divide-y divide-zinc-800">
        {shown.filter((id) => id in items).map((id) => {
          const alert = items[id]
          return (
            <li key={id} className="break-words py-3 text-sm">
              <p className="break-all font-mono text-zinc-400">{id}</p>
              {alert ? <>
                <p>{fraudTypeLabel(alert.fraud_type)}</p>
                <p>{severityLabel(alert.severity)} · {formatAmount(alert.amount, alert.currency)}</p>
                <button
                  type="button"
                  aria-expanded={opened.has(id)}
                  aria-label={`${id} ayrıntıları`}
                  onClick={() => setOpened((prev) => {
                    const next = new Set(prev)
                    if (!next.delete(id)) next.add(id)
                    return next
                  })}
                  className="mt-1 text-blue-400 underline"
                >
                  {opened.has(id) ? "Ayrıntıları gizle" : "Ayrıntıları göster"}
                </button>
                {opened.has(id) && <AlertDetails alert={alert} />}
              </> : <p className="text-zinc-500">Alarmın ayrıntıları yüklenemedi.</p>}
            </li>
          )
        })}
      </ul>
      {loading ? <LoadingState label="Alarmlar yükleniyor..." /> : rest > 0 && (
        <button
          type="button"
          onClick={() => setCount((value) => value + STEP)}
          className="mt-2 rounded bg-zinc-800 px-3 py-2 text-sm"
        >
          Daha fazla göster (+{rest} alarm)
        </button>
      )}
    </section>
  )
}
