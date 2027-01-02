import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import {
  ApiError,
  apiRequest,
  canWrite,
  fetchWithAuth,
  getRefreshToken,
  getToken,
  login,
  logout,
  refreshTokens,
  setSessionExpiredHandler,
  setStoredUser,
  setTokens,
  type User,
} from "./auth"

const API = "http://127.0.0.1:8000"

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  })
}

function tokens(n: number) {
  return {
    access_token: `access-${n}`,
    refresh_token: `refresh-${n}`,
    token_type: "bearer",
    expires_in: 1800,
  }
}

/** Routes each fetch through `handler`, recording calls with their bearer token. */
function mockFetch(handler: (url: string, auth: string | null, init: RequestInit) => Response) {
  const calls: { url: string; auth: string | null }[] = []
  const fn = vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = String(input).replace(API, "")
    const auth = new Headers(init.headers).get("Authorization")
    calls.push({ url, auth })
    return handler(url, auth, init)
  })
  vi.stubGlobal("fetch", fn)
  return calls
}

let expired: ReturnType<typeof vi.fn>

beforeEach(() => {
  localStorage.clear()
  setTokens(tokens(1))
  expired = vi.fn()
  setSessionExpiredHandler(expired)
})

afterEach(() => {
  setSessionExpiredHandler(null)
  vi.unstubAllGlobals()
})

describe("refresh with several tabs", () => {
  it("uses the tokens of the tab that refreshed first", async () => {
    const calls = mockFetch(() => json(200, tokens(3)))
    vi.stubGlobal("navigator", {
      locks: {
        request: async (_name: string, run: () => Promise<unknown>) => {
          setTokens(tokens(2)) // the other tab had the lock until now
          return run()
        },
      },
    })
    expect(await refreshTokens()).toBe("access-2")
    expect(calls).toHaveLength(0)
  })

  it("does not sign out when another tab used the refresh token first", async () => {
    mockFetch(() => {
      setTokens(tokens(2))
      return json(401, { detail: "Invalid refresh token" })
    })
    expect(await refreshTokens()).toBe("access-2")
    expect(getRefreshToken()).toBe("refresh-2")
  })
})

describe("fetchWithAuth", () => {
  it("sends the stored access token", async () => {
    const calls = mockFetch(() => json(200, { ok: true }))

    const res = await fetchWithAuth("/api/v1/alerts")

    expect(res.status).toBe(200)
    expect(calls).toEqual([{ url: "/api/v1/alerts", auth: "Bearer access-1" }])
  })

  it("refreshes once on 401 and retries with the new token", async () => {
    const calls = mockFetch((url, auth) => {
      if (url === "/api/v1/auth/refresh") return json(200, tokens(2))
      return auth === "Bearer access-2" ? json(200, []) : json(401, { detail: "expired" })
    })

    const res = await fetchWithAuth("/api/v1/cases")

    expect(res.status).toBe(200)
    expect(calls.map((c) => c.url)).toEqual([
      "/api/v1/cases",
      "/api/v1/auth/refresh",
      "/api/v1/cases",
    ])
    expect(getToken()).toBe("access-2")
    expect(getRefreshToken()).toBe("refresh-2")
    expect(expired).not.toHaveBeenCalled()
  })

  it("shares one refresh between concurrent 401s", async () => {
    const calls = mockFetch((url, auth) => {
      if (url === "/api/v1/auth/refresh") return json(200, tokens(2))
      return auth === "Bearer access-2" ? json(200, []) : json(401, {})
    })

    const results = await Promise.all([
      fetchWithAuth("/api/v1/alerts"),
      fetchWithAuth("/api/v1/cases"),
      fetchWithAuth("/api/v1/system/stats"),
    ])

    expect(results.map((r) => r.status)).toEqual([200, 200, 200])
    expect(calls.filter((c) => c.url === "/api/v1/auth/refresh")).toHaveLength(1)
  })

  it("ends the session when the retried request is still 401", async () => {
    const calls = mockFetch((url) =>
      url === "/api/v1/auth/refresh" ? json(200, tokens(2)) : json(401, {})
    )

    await expect(fetchWithAuth("/api/v1/alerts")).rejects.toMatchObject({
      kind: "unauthorized",
    })

    expect(calls.filter((c) => c.url === "/api/v1/auth/refresh")).toHaveLength(1)
    expect(expired).toHaveBeenCalledTimes(1)
    expect(getToken()).toBeNull()
  })

  it("ends the session when the refresh token is rejected", async () => {
    mockFetch(() => json(401, {}))

    await expect(fetchWithAuth("/api/v1/alerts")).rejects.toBeInstanceOf(ApiError)

    expect(expired).toHaveBeenCalledTimes(1)
    expect(getToken()).toBeNull()
    expect(getRefreshToken()).toBeNull()
  })

  it("keeps the session on a network error", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")))

    await expect(fetchWithAuth("/api/v1/alerts")).rejects.toMatchObject({ kind: "network" })

    expect(expired).not.toHaveBeenCalled()
    expect(getToken()).toBe("access-1")
  })

  it("keeps the session when the refresh is rate limited", async () => {
    mockFetch((url) =>
      url === "/api/v1/auth/refresh"
        ? json(429, { detail: { code: "rate_limited", retry_after: 7 } })
        : json(401, {})
    )

    await expect(fetchWithAuth("/api/v1/alerts")).rejects.toMatchObject({
      kind: "rate_limited",
      message: "Çok fazla deneme yapıldı. 7 saniye sonra tekrar deneyin.",
    })

    expect(expired).not.toHaveBeenCalled()
    expect(getToken()).toBe("access-1")
    expect(getRefreshToken()).toBe("refresh-1")
  })

  it.each([500, 502, 503])("keeps the session when the refresh answers %i", async (status) => {
    mockFetch((url) => (url === "/api/v1/auth/refresh" ? json(status, {}) : json(401, {})))

    await expect(fetchWithAuth("/api/v1/alerts")).rejects.toMatchObject({ kind: "server", status })

    expect(expired).not.toHaveBeenCalled()
    expect([getToken(), getRefreshToken()]).toEqual(["access-1", "refresh-1"])
  })

  it("passes 403 through without refreshing", async () => {
    const calls = mockFetch(() => json(403, { detail: "Access denied" }))

    const res = await fetchWithAuth("/api/v1/alerts/1/dismiss", { method: "POST" })

    expect(res.status).toBe(403)
    expect(calls).toHaveLength(1)
    expect(expired).not.toHaveBeenCalled()
  })
})

describe("logout", () => {
  it("ends the session on the server, also without a valid access token", async () => {
    const bodies: unknown[] = []
    const calls = mockFetch((_url, _auth, init) => {
      bodies.push(JSON.parse(String(init.body)))
      return json(200, {})
    })
    await logout()
    expect(getToken()).toBeNull()
    expect(getRefreshToken()).toBeNull()
    expect(calls).toEqual([{ url: "/api/v1/auth/logout", auth: null }])
    expect(bodies).toEqual([{ refresh_token: "refresh-1" }])
    await logout()
    expect(calls).toHaveLength(1)
  })

  it("signs this browser out when the API does not answer", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.reject(new TypeError("down"))))
    await logout()
    expect(getToken()).toBeNull()
  })

  it("does not sign in again when a refresh answers after it", async () => {
    let answer: (response: Response) => void = () => {}
    const urls: string[] = []
    vi.stubGlobal("fetch", vi.fn((url: string) => {
      urls.push(String(url).replace(API, ""))
      if (!String(url).endsWith("/refresh")) return Promise.resolve(json(200, {}))
      return new Promise<Response>((resolve) => { answer = resolve })
    }))
    const refreshing = refreshTokens()
    await logout()
    answer(json(200, tokens(2)))
    expect(await refreshing).toBeNull()
    expect(getToken()).toBeNull()
    expect(urls.filter((url) => url.endsWith("/logout"))).toHaveLength(2)
  })
})

describe("another account signs in while the tokens are refreshed", () => {
  const signIn = (n: number, user_id: string) => {
    setTokens(tokens(n))
    setStoredUser({ user_id } as User)
  }

  it.each([200, 401])("keeps its session when the refresh answers %i", async (status) => {
    signIn(1, "first")
    const revoked: unknown[] = []
    const calls = mockFetch((url, _auth, init) => {
      if (url.endsWith("/auth/logout")) revoked.push(JSON.parse(String(init.body)))
      if (!url.endsWith("/auth/refresh")) return json(401, {})
      signIn(9, "second")
      return json(status, tokens(2))
    })
    await expect(fetchWithAuth("/api/v1/alerts", { method: "POST" })).rejects.toMatchObject({ status: 401 })

    expect([getToken(), getRefreshToken()]).toEqual(["access-9", "refresh-9"])
    expect(expired).not.toHaveBeenCalled()
    expect(calls.filter((c) => c.url === "/api/v1/alerts")).toHaveLength(1) // not repeated as "second"
    expect(revoked).toEqual(status === 200 ? [{ refresh_token: "refresh-2" }] : [])
  })
})

describe("login", () => {
  it("tells how long to wait after too many failed attempts", async () => {
    mockFetch(() => json(429, { detail: { code: "rate_limited", retry_after: 42 } }))

    await expect(login("analyst", "wrong")).rejects.toThrow("42 saniye sonra")
  })

  it.each([
    [401, "Invalid username or password", "Kullanıcı adı veya parola yanlış."],
    [401, "Account is inactive", "Hesabınız kapalı. Yöneticinize başvurun."],
    [500, "boom", "Giriş yapılamadı. Biraz sonra tekrar deneyin."],
  ])("explains a %i answer (%s) in Turkish", async (status, detail, message) => {
    mockFetch(() => json(status, { detail }))
    await expect(login("analyst", "x")).rejects.toThrow(message)
  })

  it("says that the server does not answer", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Failed to fetch") }))
    await expect(login("analyst", "x")).rejects.toThrow("Sunucuya ulaşılamıyor.")
  })
})

describe("apiRequest", () => {
  it("returns parsed JSON and sets the JSON content type for string bodies", async () => {
    const fetchSpy = vi.fn<typeof fetch>(async () => json(201, { case_id: "c1" }))
    vi.stubGlobal("fetch", fetchSpy)

    const body = await apiRequest<{ case_id: string }>("/api/v1/cases", {
      method: "POST",
      body: JSON.stringify({ title: "x" }),
    })

    expect(body).toEqual({ case_id: "c1" })
    const init = fetchSpy.mock.calls[0][1] as RequestInit
    expect(new Headers(init.headers).get("Content-Type")).toBe("application/json")
  })

  it.each([
    [403, "forbidden"],
    [404, "not_found"],
    [409, "conflict"],
    [422, "validation"],
    [500, "server"],
  ] as const)("maps %i to ApiError kind %s with the backend detail", async (status, kind) => {
    mockFetch(() => json(status, { detail: "backend says no" }))

    const err = await apiRequest("/api/v1/cases").catch((e) => e)

    expect(err).toBeInstanceOf(ApiError)
    expect(err).toMatchObject({ status, kind, message: "backend says no" })
  })
})

describe("canWrite", () => {
  const user = (role: User["role"]) => ({ role }) as User

  it("allows analyst and admin, not viewer or anonymous", () => {
    expect(canWrite(user("analyst"))).toBe(true)
    expect(canWrite(user("admin"))).toBe(true)
    expect(canWrite(user("viewer"))).toBe(false)
    expect(canWrite(null)).toBe(false)
  })
})
