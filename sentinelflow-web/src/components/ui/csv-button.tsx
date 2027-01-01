"use client"

import { useState } from "react"
import { Download } from "lucide-react"
import { describeError } from "@/components/ui/request-state"
import { useAuth } from "@/contexts/auth-context"
import { canWrite } from "@/lib/auth"
import { listAsCsv, MAX_CSV_ROWS, type CsvList } from "@/lib/csv"

const fileNames: Record<CsvList, string> = { alerts: "alarmlar", cases: "vakalar" }

/** Downloads the filtered list; analysts and admins only, because it holds names and IBANs. */
export function CsvButton({ list, filters }: { list: CsvList; filters: Record<string, string | null> }) {
  const { user } = useAuth()
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState<string | null>(null)
  if (!canWrite(user)) return null

  async function download() {
    setBusy(true)
    setMessage(null)
    try {
      const { text, count, total } = await listAsCsv(list, filters)
      const url = URL.createObjectURL(new Blob([text], { type: "text/csv;charset=utf-8" }))
      const link = document.createElement("a")
      link.href = url
      link.download = `${fileNames[list]}-${new Date().toLocaleDateString("sv-SE", { timeZone: "Europe/Istanbul" })}.csv`
      link.click()
      URL.revokeObjectURL(url)
      if (total > MAX_CSV_ROWS) {
        setMessage(`Yalnız en yeni ${count} kayıt indirildi (toplam ${total}). Kalanı için filtre seçin.`)
      }
    } catch (err) {
      setMessage(`İndirilemedi: ${describeError(err)}`)
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <button
        type="button"
        aria-label="CSV indir"
        title="Listeyi CSV olarak indir"
        disabled={busy}
        onClick={() => void download()}
        className="p-2 bg-zinc-900 border border-zinc-800 rounded-lg text-zinc-400 hover:text-white transition-colors disabled:cursor-wait disabled:opacity-50"
      >
        <Download className="h-5 w-5" />
      </button>
      {message && <p role="status" className="max-w-xs text-xs text-amber-300">{message}</p>}
    </>
  )
}
