import { describe, expect, it } from "vitest"
import { formatAmount } from "./amount"

describe("formatAmount", () => {
  it.each([
    [300, "300 TRY"],
    [150000, "150.000 TRY"],
    [9985.2, "9.985,20 TRY"],
    [10347.43, "10.347,43 TRY"],
    [0.1 + 0.2, "0,30 TRY"],
  ])("writes %s as %s", (amount, text) => {
    expect(formatAmount(amount, "TRY")).toBe(text)
  })
})
