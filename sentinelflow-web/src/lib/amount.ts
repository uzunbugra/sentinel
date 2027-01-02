/** "300 TRY", "9.985,20 TRY": with kuruş always two digits, as on a bank statement. */
export function formatAmount(amount: number, currency: string): string {
  const digits = Number.isInteger(amount) ? 0 : 2
  const number = amount.toLocaleString("tr-TR", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  })
  return `${number} ${currency}`
}
