import Link from "next/link"
import { FullPageMessage, messageAction } from "@/components/ui/full-page-message"

export default function NotFound() {
  return (
    <FullPageMessage title="Sayfa bulunamadı" text="Bu adreste bir sayfa yok. Bağlantı eski ya da yanlış yazılmış olabilir.">
      <Link href="/dashboard" className={messageAction}>
        Panoya git
      </Link>
    </FullPageMessage>
  )
}
