"use client"

import { useCallback, useEffect, useState } from "react"
import { Users } from "lucide-react"

import { Header } from "@/components/layout/header"
import { ErrorState, LoadingState } from "@/components/ui/request-state"
import { CreateUserForm } from "@/components/users/create-user-form"
import { ResetPasswordDialog } from "@/components/users/reset-password-dialog"
import { useAuth } from "@/contexts/auth-context"
import { useWebSocket } from "@/hooks/use-websocket"
import { hasRole, type UserRole } from "@/lib/auth"
import { formatDateTime } from "@/lib/datetime"
import {
  describeAccountError,
  listAccounts,
  ROLE_LABELS,
  updateAccess,
  type Account,
} from "@/lib/users"

export default function UsersPage() {
  const { isConnected } = useWebSocket()
  const { user } = useAuth()

  return (
    <div className="min-h-screen bg-zinc-950">
      <Header isConnected={isConnected} />
      <main className="mx-auto max-w-6xl space-y-6 p-4 lg:p-6">
        <h1 className="flex items-center gap-2 text-xl font-semibold text-white">
          <Users className="h-5 w-5 text-indigo-400" />
          Kullanıcılar
        </h1>
        {hasRole(user, "admin") ? (
          <UserAdministration ownId={user?.user_id} />
        ) : (
          <p role="alert" className="rounded-lg border border-zinc-800 bg-zinc-900 p-4 text-sm text-zinc-300">
            Kullanıcı yönetimi yalnız yönetici rolü içindir.
          </p>
        )}
      </main>
    </div>
  )
}

type Notice = { kind: "done" | "error"; text: string }

function UserAdministration({ ownId }: { ownId?: string }) {
  const [accounts, setAccounts] = useState<Account[] | null>(null)
  const [loadError, setLoadError] = useState<unknown>(null)
  const [notice, setNotice] = useState<Notice | null>(null)
  const [busyId, setBusyId] = useState<string | null>(null)
  const [resetting, setResetting] = useState<Account | null>(null)

  const load = useCallback(async () => {
    setLoadError(null)
    try {
      setAccounts(await listAccounts())
    } catch (err) {
      setLoadError(err)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  async function change(account: Account, update: { role: UserRole } | { active: boolean }, done: string) {
    setBusyId(account.user_id)
    setNotice(null)
    try {
      const changed = await updateAccess(account.user_id, update)
      setAccounts((prev) => prev?.map((a) => (a.user_id === changed.user_id ? changed : a)) ?? null)
      setNotice({ kind: "done", text: done })
    } catch (err) {
      setNotice({ kind: "error", text: describeAccountError(err) })
    } finally {
      setBusyId(null)
    }
  }

  return (
    <>
      <CreateUserForm
        onCreated={(account) => {
          setNotice({ kind: "done", text: `${account.username} hesabı oluşturuldu.` })
          void load()
        }}
      />

      {notice && (
        <p
          role={notice.kind === "error" ? "alert" : "status"}
          className={notice.kind === "error" ? "text-sm text-red-400" : "text-sm text-emerald-300"}
        >
          {notice.text}
        </p>
      )}

      <section aria-label="Hesaplar" className="overflow-x-auto rounded-xl border border-zinc-800 bg-zinc-900/50 p-4">
        {loadError !== null ? (
          <ErrorState error={loadError} onRetry={() => void load()} />
        ) : accounts === null ? (
          <LoadingState />
        ) : (
          <table className="w-full min-w-[720px] text-sm">
            <caption className="sr-only">Hesaplar</caption>
            <thead>
              <tr className="text-left text-xs text-zinc-500">
                <th scope="col" className="py-1 font-normal">Kullanıcı</th>
                <th scope="col" className="py-1 font-normal">E-posta</th>
                <th scope="col" className="py-1 font-normal">Rol</th>
                <th scope="col" className="py-1 font-normal">Durum</th>
                <th scope="col" className="py-1 font-normal">Son giriş</th>
                <th scope="col" className="py-1 text-right font-normal">İşlemler</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-800">
              {accounts.map((account) => (
                <AccountRow
                  key={account.user_id}
                  account={account}
                  own={account.user_id === ownId}
                  busy={busyId !== null}
                  onRole={(role) =>
                    void change(account, { role }, `${account.username}: yeni rol ${ROLE_LABELS[role]}.`)
                  }
                  onActive={(active) =>
                    void change(
                      account,
                      { active },
                      active
                        ? `${account.username} hesabı açıldı.`
                        : `${account.username} hesabı kapatıldı, oturumları sonlandırıldı.`
                    )
                  }
                  onReset={() => setResetting(account)}
                />
              ))}
            </tbody>
          </table>
        )}
      </section>

      {resetting && (
        <ResetPasswordDialog
          account={resetting}
          onClose={() => setResetting(null)}
          onDone={() => {
            setNotice({ kind: "done", text: `${resetting.username} hesabının parolası sıfırlandı.` })
            setResetting(null)
          }}
        />
      )}
    </>
  )
}

interface AccountRowProps {
  account: Account
  own: boolean
  busy: boolean
  onRole: (role: UserRole) => void
  onActive: (active: boolean) => void
  onReset: () => void
}

const actionClass =
  "rounded border border-zinc-700 px-2 py-1 text-xs text-zinc-300 hover:bg-zinc-800 disabled:opacity-50"

function AccountRow({ account, own, busy, onRole, onActive, onReset }: AccountRowProps) {
  const active = account.status === "active"
  return (
    <tr>
      <th scope="row" className="py-2 pr-2 text-left font-normal text-zinc-200">
        {account.username}
        <span className="block text-xs text-zinc-500">{account.full_name}</span>
      </th>
      <td className="py-2 pr-2 text-zinc-300">{account.email}</td>
      <td className="py-2 pr-2">
        {/* Admins do not lock themselves out by mistake; another admin can change this. */}
        <select
          aria-label={`${account.username} rolü`}
          value={account.role}
          disabled={own || busy}
          onChange={(e) => onRole(e.target.value as UserRole)}
          className="rounded-lg border border-zinc-800 bg-zinc-950 px-2 py-1 text-zinc-200 disabled:opacity-50"
        >
          {Object.entries(ROLE_LABELS).map(([role, label]) => (
            <option key={role} value={role}>
              {label}
            </option>
          ))}
        </select>
      </td>
      <td className={active ? "py-2 pr-2 text-emerald-300" : "py-2 pr-2 text-zinc-500"}>
        {active ? "Açık" : "Kapalı"}
      </td>
      <td className="py-2 pr-2 text-zinc-400">{formatDateTime(account.last_login)}</td>
      <td className="py-2 text-right">
        {own ? (
          <span className="text-xs text-zinc-500">Kendi hesabınız</span>
        ) : (
          <span className="inline-flex gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={onReset}
              aria-label={`${account.username} parolasını sıfırla`}
              className={actionClass}
            >
              Parolasını sıfırla
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => onActive(!active)}
              aria-label={`${account.username} hesabını ${active ? "kapat" : "aç"}`}
              className={actionClass}
            >
              {active ? "Kapat" : "Aç"}
            </button>
          </span>
        )}
      </td>
    </tr>
  )
}
