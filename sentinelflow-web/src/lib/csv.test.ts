import { beforeEach, describe, expect, it, vi } from "vitest"

vi.mock("./auth", async (orig) => ({ ...(await orig()), apiRequest: vi.fn() }))

import { sampleCase } from "@/test/case-fixtures"
import { apiRequest } from "./auth"
import { listAsCsv, MAX_CSV_ROWS, toCsv } from "./csv"

const mockApi = vi.mocked(apiRequest)
beforeEach(() => mockApi.mockReset())

const alert = (n: number) => ({ alert_id: `ALERT-${n}`, detected_at: "2026-10-12T21:30:00+00:00", amount: 1234.5 })

describe("toCsv", () => {
  const cell = (value: string | number | boolean | null) => toCsv([["X", () => value]], [1]).split("\r\n")[1]

  it("writes cells for a Turkish Excel", () => {
    expect(cell(1234.5)).toBe("1234,5")
    expect(cell(-5)).toBe("-5")
    expect(cell(null)).toBe("")
    expect(cell(true)).toBe("Evet")
    expect(cell('Ali; "Veli"')).toBe('"Ali; ""Veli"""')
    expect(toCsv([["Şehir", () => "İzmir"]], [1])).toBe("\uFEFFŞehir\r\nİzmir\r\n")
  })

  it("makes text harmless that Excel would run as a formula", () => {
    for (const text of ["=1+1", "+1", "-1", "@SUM(A1)"]) expect(cell(text)).toBe(`'${text}`)
    expect(cell('=HYPERLINK("http://x";"y")')).toBe(`"'=HYPERLINK(""http://x"";""y"")"`)
  })
})

describe("listAsCsv", () => {
  it("reads every page with the filters and lists a moved alert once", async () => {
    const first = Array.from({ length: 100 }, (_, n) => alert(n))
    mockApi
      .mockResolvedValueOnce({ total: 101, alerts: first })
      .mockResolvedValueOnce({ total: 102, alerts: [alert(99), alert(100)] })
    const { text, count } = await listAsCsv("alerts", { severity: "high", fraud_type: null })
    expect(count).toBe(101)
    expect(text.trim().split("\r\n")).toHaveLength(102)
    expect(text).toContain("ALERT-100;13.10.2026 00:30;")
    expect(mockApi.mock.calls.map(([url]) => url)).toEqual([
      "/api/v1/alerts?page_size=100&severity=high&page=1",
      "/api/v1/alerts?page_size=100&severity=high&page=2",
    ])
  })

  it("stops at the limit", async () => {
    mockApi.mockResolvedValue({ total: 1_000_000, alerts: [alert(1)] })
    expect((await listAsCsv("alerts", {})).total).toBe(1_000_000)
    expect(mockApi).toHaveBeenCalledTimes(MAX_CSV_ROWS / 100)
  })

  it("lists cases with the labels of the page", async () => {
    mockApi.mockResolvedValueOnce({ total: 1, cases: [sampleCase] })
    const { text } = await listAsCsv("cases", {})
    expect(text).toContain("CASE-001;Transfer incelemesi;Yeni;P3;2;;;13.10.2026 00:30;16.10.2026 00:30;Evet;;\r\n")
  })
})
