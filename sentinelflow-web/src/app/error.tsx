"use client"

import { useEffect } from "react"
import { FullPageMessage, messageAction } from "@/components/ui/full-page-message"

/** Shown when a page fails, also when a new version was installed while it was open. */
export default function PageError({ error }: { error: Error & { digest?: string } }) {
  useEffect(() => console.error(error), [error])

  return (
    <FullPageMessage
      title="Sayfa gösterilemedi"
      text="Beklenmeyen bir hata oluştu ya da uygulama siz buradayken güncellendi. Sayfayı yenileyin."
    >
      <button type="button" onClick={() => window.location.reload()} className={messageAction}>
        Sayfayı yenile
      </button>
      {/* A full load: after an update the files of the other pages are new as well. */}
      <a href="/dashboard" className={messageAction}>
        Panoya git
      </a>
    </FullPageMessage>
  )
}
