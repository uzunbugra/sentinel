"use client"

import { useEffect, useRef, useState, type FormEvent } from "react"

import { keyboardFocusWithin } from "@/components/ui/keyboard-focus"
import { useModal } from "@/components/ui/use-modal"
import { describeAccountError, passwordProblem, resetPassword, type Account } from "@/lib/users"

interface ResetPasswordDialogProps {
  account: Account
  onClose: () => void
  onDone: () => void
}

export function ResetPasswordDialog({ account, onClose, onDone }: ResetPasswordDialogProps) {
  const [password, setPassword] = useState("")
  const [error, setError] = useState<string | null>(null)
  const [sending, setSending] = useState(false)
  const dialog = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLInputElement>(null)

  useModal(dialog, () => {
    if (!sending) onClose()
  })
  useEffect(() => input.current?.focus(), [])

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (sending) return
    const invalid = passwordProblem(password)
    setError(invalid)
    if (invalid) return
    setSending(true)
    try {
      await resetPassword(account.user_id, password)
      onDone()
    } catch (err) {
      setError(describeAccountError(err))
      setSending(false)
    }
  }

  return (
    <div className={"fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 " + keyboardFocusWithin}>
      <div
        ref={dialog}
        role="dialog"
        aria-modal="true"
        aria-labelledby="reset-password-title"
        className="w-full max-w-md rounded-xl border border-zinc-700 bg-zinc-900 p-6 text-zinc-300"
      >
        <h2 id="reset-password-title" className="mb-2 text-lg font-semibold text-white">
          Parola sıfırla: {account.username}
        </h2>
        <p className="mb-4 text-sm text-zinc-400">
          Eski parola çalışmaz ve kullanıcı en geç 30 dakika içinde yeniden giriş yapmak zorunda kalır.
        </p>
        <form onSubmit={submit} noValidate className="space-y-3">
          <label className="block space-y-1">
            <span className="text-xs text-zinc-400">Yeni parola</span>
            <input
              ref={input}
              type="password"
              autoComplete="new-password"
              className="w-full rounded-lg border border-zinc-700 bg-zinc-800 p-2 text-white"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>
          {error && (
            <p role="alert" className="text-sm text-red-400">
              {error}
            </p>
          )}
          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={onClose}
              disabled={sending}
              className="rounded-lg border border-zinc-700 px-4 py-2 text-sm text-zinc-300 hover:bg-zinc-800"
            >
              Vazgeç
            </button>
            <button
              type="submit"
              disabled={sending}
              className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
            >
              {sending ? "Kaydediliyor..." : "Parolayı sıfırla"}
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}
