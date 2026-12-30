import { apiRequest, type UserRole } from "./auth"
import { caseErrorCode } from "./cases"
import { config } from "./config"
import { passwordRuleErrors } from "./password"
import { describeError } from "@/components/ui/request-state"

// `/api/v1/users` (SF-604), admins only. The backend keeps at least one active
// admin and answers 409 `last_admin` otherwise.

export interface Account {
  user_id: string
  username: string
  email: string
  full_name: string
  role: UserRole
  status: string
  last_login: string | null
}

export interface NewAccount {
  username: string
  email: string
  full_name: string
  password: string
  role: UserRole
}

export const ROLE_LABELS: Record<UserRole, string> = {
  admin: "Yönetici",
  analyst: "Analist",
  viewer: "İzleyici",
}

export const EMPTY_ACCOUNT: NewAccount = {
  username: "",
  email: "",
  full_name: "",
  password: "",
  role: "viewer",
}

/** First problem with a password chosen by the admin, or null. */
export function passwordProblem(password: string): string | null {
  const rule = passwordRuleErrors(password)[0]
  return rule ? `Parola: ${rule.charAt(0).toLocaleLowerCase("tr-TR")}${rule.slice(1)}` : null
}

/** First problem with the form, or null when it can be sent (rules of `UserCreate`). */
export function validateAccount(form: NewAccount): string | null {
  if (!/^[a-zA-Z0-9_]{3,50}$/.test(form.username.trim())) {
    return "Kullanıcı adı 3–50 karakter olmalı; yalnız İngilizce harf, rakam ve alt çizgi içerebilir."
  }
  if (!form.full_name.trim()) return "Ad soyad gerekli."
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(form.email.trim())) return "E-posta adresi geçersiz."
  return passwordProblem(form.password)
}

export function listAccounts(): Promise<Account[]> {
  return apiRequest<Account[]>(config.endpoints.users)
}

export function createAccount(form: NewAccount): Promise<Account> {
  return apiRequest<Account>(config.endpoints.users, {
    method: "POST",
    body: JSON.stringify({
      ...form,
      username: form.username.trim(),
      email: form.email.trim(),
      full_name: form.full_name.trim(),
    }),
  })
}

export function updateAccess(
  userId: string,
  change: { role: UserRole } | { active: boolean }
): Promise<Account> {
  return apiRequest<Account>(config.endpoints.userDetail(userId), {
    method: "PATCH",
    body: JSON.stringify(change),
  })
}

export async function resetPassword(userId: string, password: string): Promise<void> {
  await apiRequest<void>(config.endpoints.userResetPassword(userId), {
    method: "POST",
    body: JSON.stringify({ new_password: password }),
  })
}

export function describeAccountError(err: unknown): string {
  switch (caseErrorCode(err)) {
    case "username_taken":
      return "Bu kullanıcı adı zaten var."
    case "email_taken":
      return "Bu e-posta adresi başka bir hesapta kayıtlı."
    case "last_admin":
      return "Son etkin yönetici kapatılamaz veya rolü düşürülemez."
    case "user_not_found":
      return "Hesap bulunamadı."
    default:
      return describeError(err)
  }
}
