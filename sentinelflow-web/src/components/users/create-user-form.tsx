"use client"

import { useState, type FormEvent } from "react"

import type { UserRole } from "@/lib/auth"
import {
  createAccount,
  describeAccountError,
  EMPTY_ACCOUNT,
  ROLE_LABELS,
  validateAccount,
  type Account,
  type NewAccount,
} from "@/lib/users"

const inputClass =
  "w-full rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-sm text-zinc-200 focus:border-indigo-500 focus:outline-none"

export function CreateUserForm({ onCreated }: { onCreated: (account: Account) => void }) {
  const [form, setForm] = useState<NewAccount>(EMPTY_ACCOUNT)
  const [error, setError] = useState<string | null>(null)
  const [sending, setSending] = useState(false)

  const set = (field: keyof NewAccount) => (value: string) =>
    setForm((prev) => ({ ...prev, [field]: value }))

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (sending) return
    const invalid = validateAccount(form)
    setError(invalid)
    if (invalid) return
    setSending(true)
    try {
      const account = await createAccount(form)
      setForm(EMPTY_ACCOUNT)
      onCreated(account)
    } catch (err) {
      setError(describeAccountError(err))
    } finally {
      setSending(false)
    }
  }

  return (
    <form
      onSubmit={submit}
      aria-label="Yeni hesap"
      noValidate
      autoComplete="off"
      className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-900/50 p-4"
    >
      <h2 className="text-sm font-medium text-white">Yeni hesap</h2>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <label className="block space-y-1">
          <span className="text-xs text-zinc-400">Kullanıcı adı</span>
          <input className={inputClass} value={form.username} onChange={(e) => set("username")(e.target.value)} />
        </label>
        <label className="block space-y-1">
          <span className="text-xs text-zinc-400">Ad soyad</span>
          <input className={inputClass} value={form.full_name} onChange={(e) => set("full_name")(e.target.value)} />
        </label>
        <label className="block space-y-1">
          <span className="text-xs text-zinc-400">E-posta</span>
          <input
            type="email"
            className={inputClass}
            value={form.email}
            onChange={(e) => set("email")(e.target.value)}
          />
        </label>
        <label className="block space-y-1">
          <span className="text-xs text-zinc-400">Parola</span>
          <input
            type="password"
            autoComplete="new-password"
            className={inputClass}
            value={form.password}
            onChange={(e) => set("password")(e.target.value)}
          />
        </label>
        <label className="block space-y-1">
          <span className="text-xs text-zinc-400">Rol</span>
          <select
            className={inputClass}
            value={form.role}
            onChange={(e) => set("role")(e.target.value as UserRole)}
          >
            {Object.entries(ROLE_LABELS).map(([role, label]) => (
              <option key={role} value={role}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <div className="flex items-end">
          <button
            type="submit"
            disabled={sending}
            className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
          >
            {sending ? "Oluşturuluyor..." : "Hesap oluştur"}
          </button>
        </div>
      </div>
      <p className="text-xs text-zinc-500">
        Parola en az 8 karakter olmalı, bir büyük harf ve bir rakam içermeli. Kullanıcıya özel bir
        kanaldan iletin; ilk girişte değiştirmesini isteyin.
      </p>
      {error && (
        <p role="alert" className="text-sm text-red-400">
          {error}
        </p>
      )}
    </form>
  )
}
