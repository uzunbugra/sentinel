import { describe, expect, it } from "vitest"
import { severityLabel } from "./severity"

describe("severityLabel", () => {
  it("uses the Turkish name, and the raw value when it is unknown", () => {
    expect(["critical", "high", "medium", "low"].map(severityLabel)).toEqual([
      "Kritik", "Yüksek", "Orta", "Düşük",
    ])
    expect(severityLabel("CRITICAL")).toBe("Kritik")
    expect(severityLabel("info")).toBe("info")
  })
})
