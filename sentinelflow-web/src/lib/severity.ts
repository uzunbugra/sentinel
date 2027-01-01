// Alarm seviyelerinin arayuzde gosterilen Turkce adlari (bkz. fraud-types.ts).
export const severityLabels: Record<string, string> = {
  critical: "Kritik",
  high: "Yüksek",
  medium: "Orta",
  low: "Düşük",
}

export function severityLabel(severity: string): string {
  return severityLabels[severity.toLowerCase()] ?? severity
}
