import Link from "next/link"
import { config } from "@/lib/config"
import { validateIban } from "@/lib/graph"

/** An account number, with a link to its transactions on the graph page. */
export function AccountIban({ iban }: { iban: string }) {
  const linked = config.features.enableNetworkGraph && validateIban(iban) === null
  return (
    <p className="text-xs text-zinc-500">
      <span className="font-mono">{iban}</span>
      {linked && (
        <Link
          href={`/graph?iban=${encodeURIComponent(iban.trim())}`}
          aria-label={`${iban} hesabını ağ grafiğinde aç`}
          className="ml-2 whitespace-nowrap text-blue-400 underline"
        >
          Ağ grafiğinde aç
        </Link>
      )}
    </p>
  )
}
