import { afterEach, describe, expect, it, vi } from "vitest"
import { formatDate, formatDateTime, formatAlertTime } from "./datetime"

afterEach(() => void vi.useRealTimers())

describe("İstanbul tarih gösterimi", () => {
  it("UTC tarihini İstanbul'da ertesi günün saatiyle gösterir", () => {
    expect(formatDateTime("2026-10-12T21:30:00+00:00")).toBe("13.10.2026 00:30")
    expect(formatDate("2026-10-12T21:30:00+00:00")).toBe("13.10.2026")
  })

  it("offset ve Z biçimleri aynı an için aynı sonucu verir", () => {
    expect(formatDateTime("2026-10-13T00:30:00+03:00")).toBe("13.10.2026 00:30")
    expect(formatDateTime("2026-10-12T21:30:00Z")).toBe("13.10.2026 00:30")
  })

  it("bugünün alarmında saati, eskisinde günü de gösterir", () => {
    vi.useFakeTimers({ now: new Date("2026-10-13T09:00:00Z") })
    expect(formatAlertTime("2026-10-12T21:30:05+00:00")).toBe("00:30:05") // İstanbul'da bugün
    expect(formatAlertTime("2026-10-12T20:59:05+00:00")).toBe("12.10.2026 23:59")
  })

  it.each([null, undefined, "", "invalid-date"])("geçersiz girdi için tire: %s", (value) => {
    expect(formatDate(value)).toBe("—")
    expect(formatDateTime(value)).toBe("—")
    expect(formatAlertTime(value)).toBe("—")
  })
})
