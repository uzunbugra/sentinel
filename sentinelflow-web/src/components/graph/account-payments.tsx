"use client"

import { useCallback, useEffect, useState } from "react"

import { EmptyState, ErrorState, LoadingState } from "@/components/ui/request-state"
import { formatAmount } from "@/lib/amount"
import { formatDateTime } from "@/lib/datetime"
import { shortIban } from "@/lib/graph"
import { fetchAccountPayments, type AccountPayments as Payments, type Payment } from "@/lib/payments"

const PAGE = 20
const MOST = 100

type State = { iban: string; payments?: Payments; error?: unknown }

/** The stored payments of an account; `onAccount` opens the other side of a payment. */
export function AccountPayments({ iban, onAccount }: { iban: string; onAccount: (iban: string) => void }) {
  const [limit, setLimit] = useState(PAGE)
  const [attempt, setAttempt] = useState(0)
  const [state, setState] = useState<State>({ iban })

  useEffect(() => {
    let current = true
    fetchAccountPayments(iban, limit).then(
      (payments) => current && setState({ iban, payments }),
      (error) => current && setState({ iban, error }),
    )
    return () => {
      current = false
    }
  }, [iban, limit, attempt])

  const retry = useCallback(() => {
    setState({ iban })
    setAttempt((n) => n + 1)
  }, [iban])

  const { payments, error } = state.iban === iban ? state : { payments: undefined, error: undefined }
  return (
    <section aria-labelledby="payments-title" className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-900/50 p-4">
      <h2 id="payments-title" className="text-sm font-semibold text-white">
        Son işlemler
      </h2>
      {error ? (
        <ErrorState error={error} onRetry={retry} />
      ) : !payments ? (
        <LoadingState label="İşlemler yükleniyor..." />
      ) : payments.items.length === 0 ? (
        <EmptyState message="Bu hesabın kayıtlı işlemi yok." />
      ) : (
        <>
          <div className="overflow-x-auto rounded-lg border border-zinc-800">
            <table className="w-full text-left text-sm">
              <thead className="text-xs text-zinc-500">
                <tr className="border-b border-zinc-800">
                  {["Zaman", "Yön", "Karşı hesap"].map((title) => (
                    <th key={title} className="px-3 py-2 font-medium">{title}</th>
                  ))}
                  <th className="px-3 py-2 text-right font-medium">Tutar</th>
                  <th className="px-3 py-2 text-right font-medium">Model skoru</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-800 text-zinc-300">
                {payments.items.map((payment) => (
                  <PaymentRow key={payment.transaction_id} iban={iban} payment={payment} onAccount={onAccount} />
                ))}
              </tbody>
            </table>
          </div>
          {payments.has_more &&
            (limit < MOST ? (
              <button
                type="button"
                onClick={() => setLimit(MOST)}
                className="rounded-lg border border-zinc-800 bg-zinc-800 px-3 py-1 text-xs text-zinc-300 hover:bg-zinc-700 hover:text-white"
              >
                Son {MOST} işlemi göster
              </button>
            ) : (
              <p className="text-xs text-zinc-500">Yalnız son {MOST} işlem gösteriliyor; daha eskileri de var.</p>
            ))}
        </>
      )}
    </section>
  )
}

function PaymentRow({
  iban,
  payment,
  onAccount,
}: {
  iban: string
  payment: Payment
  onAccount: (iban: string) => void
}) {
  const sent = payment.sender_iban === iban
  const other = sent ? payment.receiver_iban : payment.sender_iban
  const name = sent ? payment.receiver_name : payment.sender_name
  return (
    <tr title={payment.transaction_id}>
      <td className="whitespace-nowrap px-3 py-2 tabular-nums">{formatDateTime(payment.timestamp)}</td>
      <td className="px-3 py-2">{sent ? "Giden" : "Gelen"}</td>
      <td className="px-3 py-2">
        {name && <span className="mr-2">{name}</span>}
        <button
          type="button"
          title={other}
          aria-label={`${other} hesabını aç`}
          onClick={() => onAccount(other)}
          className="font-mono text-xs text-indigo-300 hover:underline"
        >
          {shortIban(other)}
        </button>
      </td>
      <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">
        {formatAmount(payment.amount, payment.currency)}
      </td>
      <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">
        {payment.fraud_score === null ? (
          <span className="text-zinc-500">skorlanmadı</span>
        ) : (
          <span className={payment.is_fraud ? "text-red-400" : undefined}>
            {payment.fraud_score > 0 && payment.fraud_score < 0.001
              ? "< 0,001"
              : payment.fraud_score.toLocaleString("tr-TR", { maximumFractionDigits: 3 })}
            {payment.is_fraud && " · şüpheli"}
          </span>
        )}
      </td>
    </tr>
  )
}
