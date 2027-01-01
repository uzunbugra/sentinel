"use client"

import { useState, type FormEvent } from "react"
import { XCircle } from "lucide-react"
import { describeError } from "@/components/ui/request-state"
import { apiRequest } from "@/lib/auth"
import { config } from "@/lib/config"
import { formatDateTime } from "@/lib/datetime"

export interface Dismissal {
  is_dismissed: boolean
  dismissed_by?: string | null
  dismissed_at?: string | null
  dismissed_reason?: string | null
}

/** Closes an alert as a false positive, with an optional reason. */
export function DismissForm({ alertId, onDismissed }: {
  alertId: string
  onDismissed: (dismissal: Dismissal) => void
}) {
  const [reason, setReason] = useState("")
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<unknown>(null)

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (sending) return
    setSending(true)
    setError(null)
    try {
      // The answer can hold the earlier dismissal of another analyst.
      const { is_dismissed, dismissed_by, dismissed_at, dismissed_reason } =
        await apiRequest<Dismissal>(config.endpoints.alertDismiss(alertId), {
          method: "POST",
          // In the body: a URL stays in the logs of servers and proxies.
          body: JSON.stringify({ reason: reason.trim() || null }),
        })
      onDismissed({ is_dismissed, dismissed_by, dismissed_at, dismissed_reason })
    } catch (err) {
      setError(err)
      setSending(false)
    }
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-2">
      {error !== null && (
        <p role="alert" className="text-center text-xs text-red-400">{describeError(error)}</p>
      )}
      <label className="block text-xs text-zinc-500">
        Reddetme nedeni (isteğe bağlı)
        <input
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          maxLength={500}
          placeholder="Örn. maaş ödemesi"
          className="mt-1 w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-sm text-zinc-300"
        />
      </label>
      <button
        type="submit"
        disabled={sending}
        className="flex items-center justify-center gap-2 w-full py-2 bg-zinc-800 text-zinc-300 rounded-lg hover:bg-zinc-700 transition-colors disabled:opacity-50"
      >
        <XCircle className="h-4 w-4" />
        Reddet (False Positive)
      </button>
    </form>
  )
}

/** Who dismissed the alert, when and why. */
export function DismissalNote({ dismissal }: { dismissal: Dismissal }) {
  return (
    <dl>
      <dt className="text-xs text-zinc-500 block">Reddedildi</dt>
      <dd className="text-sm text-zinc-300">
        {dismissal.dismissed_by && dismissal.dismissed_at
          ? `${dismissal.dismissed_by} · ${formatDateTime(dismissal.dismissed_at)}`
          : "Yanlış alarm olarak kapatıldı."}
      </dd>
      {dismissal.dismissed_reason && (
        <dd className="whitespace-pre-wrap break-words text-sm text-zinc-400">{dismissal.dismissed_reason}</dd>
      )}
    </dl>
  )
}
