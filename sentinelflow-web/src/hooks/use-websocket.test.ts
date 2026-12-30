import { act, renderHook } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { getToken, setSessionExpiredHandler, setTokens } from "@/lib/auth"
import { useWebSocket } from "./use-websocket"

class FakeSocket {
  static OPEN = 1
  static all: FakeSocket[] = []
  readyState = 0
  sent: string[] = []
  onopen: (() => void) | null = null
  onmessage: ((event: { data: string }) => void) | null = null
  onclose: ((event: { code: number }) => void) | null = null
  onerror: (() => void) | null = null

  constructor(readonly url: string) {
    FakeSocket.all.push(this)
  }
  send(data: string) {
    this.sent.push(data)
  }
  close() {
    this.readyState = 3
  }
  open() {
    this.readyState = 1
    this.onopen?.()
  }
  receive(data: unknown) {
    this.onmessage?.({ data: JSON.stringify(data) })
  }
  serverClose(code: number) {
    this.readyState = 3
    this.onclose?.({ code })
  }
}

const last = () => FakeSocket.all[FakeSocket.all.length - 1]
const auth = (n: number) => JSON.stringify({ type: "auth", token: `access-${n}` })
const tokens = (n: number) => ({
  access_token: `access-${n}`,
  refresh_token: `refresh-${n}`,
  token_type: "bearer",
  expires_in: 1800,
})

let expired: ReturnType<typeof vi.fn<() => void>>
let refresh: ReturnType<typeof vi.fn>

beforeEach(() => {
  vi.useFakeTimers()
  FakeSocket.all = []
  localStorage.clear()
  setTokens(tokens(1))
  expired = vi.fn<() => void>()
  setSessionExpiredHandler(expired)
  refresh = vi.fn(async () => new Response(JSON.stringify(tokens(2)), { status: 200 }))
  vi.stubGlobal("WebSocket", FakeSocket)
  vi.stubGlobal("fetch", refresh)
})

afterEach(() => {
  setSessionExpiredHandler(null)
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

/** Lets pending promises (the token refresh) settle. */
const settle = () => act(async () => void (await vi.advanceTimersByTimeAsync(0)))

function connected() {
  const view = renderHook(() => useWebSocket())
  act(() => {
    last().open()
    last().receive({ type: "connection" })
  })
  return view
}

describe("useWebSocket", () => {
  it("sends the token first, keeps it out of the URL and connects once accepted", () => {
    const { result } = renderHook(() => useWebSocket())
    act(() => last().open())

    expect(last().url).not.toContain("access-1")
    expect(last().sent).toEqual([auth(1)])
    expect(result.current.isConnected).toBe(false)

    act(() => {
      last().receive({ type: "connection" })
      last().receive({ alert_id: "ALT-1" })
    })
    expect(result.current.isConnected).toBe(true)
    expect(result.current.alerts.map((a) => a.alert_id)).toEqual(["ALT-1"])
  })

  it("renews an expired token and reconnects with the new one", async () => {
    const { result } = connected()
    act(() => last().serverClose(4401))
    await settle()

    expect(refresh).toHaveBeenCalledTimes(1)
    expect(FakeSocket.all).toHaveLength(2)
    act(() => last().open())
    expect(last().sent).toEqual([auth(2)])
    act(() => last().receive({ type: "connection" }))
    expect(result.current.isConnected).toBe(true)
    expect(expired).not.toHaveBeenCalled()
  })

  it("uses a token another request already renewed", async () => {
    connected()
    setTokens(tokens(5))
    act(() => last().serverClose(4401))
    await settle()

    expect(refresh).not.toHaveBeenCalled()
    act(() => last().open())
    expect(last().sent).toEqual([auth(5)])
  })

  it("ends the session when the refresh token is rejected", async () => {
    refresh.mockImplementation(async () => new Response("{}", { status: 401 }))
    connected()
    act(() => last().serverClose(4401))
    await settle()

    expect(expired).toHaveBeenCalledTimes(1)
    expect(getToken()).toBeNull()
    expect(FakeSocket.all).toHaveLength(1)
  })

  it("does not refresh forever when the renewed token is refused too", async () => {
    connected()
    act(() => last().serverClose(4401))
    await settle()
    act(() => last().serverClose(4401))
    await settle()

    expect(refresh).toHaveBeenCalledTimes(1)
    expect(expired).toHaveBeenCalledTimes(1)
  })

  it("keeps the session and retries while the API is unreachable", async () => {
    refresh.mockRejectedValue(new TypeError("offline"))
    connected()
    act(() => last().serverClose(4401))
    await settle()
    expect(expired).not.toHaveBeenCalled()
    expect(FakeSocket.all).toHaveLength(1)

    await act(async () => void (await vi.advanceTimersByTimeAsync(3000)))
    expect(FakeSocket.all).toHaveLength(2)
  })

  it("reconnects with a growing delay after any other close", async () => {
    connected()
    act(() => last().serverClose(1012))
    await act(async () => void (await vi.advanceTimersByTimeAsync(3000)))
    expect(FakeSocket.all).toHaveLength(2)

    act(() => last().serverClose(1006))
    await act(async () => void (await vi.advanceTimersByTimeAsync(3000)))
    expect(FakeSocket.all).toHaveLength(2)
    await act(async () => void (await vi.advanceTimersByTimeAsync(3000)))
    expect(FakeSocket.all).toHaveLength(3)
    expect(refresh).not.toHaveBeenCalled()
  })

  it("does not connect without a token", () => {
    localStorage.clear()
    renderHook(() => useWebSocket())
    expect(FakeSocket.all).toHaveLength(0)
  })

  it("stops reconnecting after unmount", async () => {
    const { unmount } = connected()
    const socket = last()
    unmount()
    expect(socket.readyState).toBe(3)
    await act(async () => void (await vi.advanceTimersByTimeAsync(60000)))
    expect(FakeSocket.all).toHaveLength(1)
  })
})
