"use client"

import { Suspense, useEffect, useRef, useState, type ReactNode } from "react"
import { useSearchParams } from "next/navigation"
import { ApiError, apiRequest } from "@/lib/auth"
import { config } from "@/lib/config"
import { LoadingState, describeError } from "@/components/ui/request-state"

interface Props<T> {
  onLoaded: (alert: T) => void
  /** Shown when the address names no alert. */
  children: ReactNode
}

/** Loads the alert named in the address (`/alerts?alert=ALERT-…`), whatever page it is on. */
export function LinkedAlert<T>(props: Props<T>) {
  return (
    // The address is only known in the browser.
    <Suspense>
      <Loader {...props} />
    </Suspense>
  )
}

function Loader<T>({ onLoaded, children }: Props<T>) {
  const alertId = useSearchParams()?.get("alert")
  const [error, setError] = useState<unknown>(null)
  const place = useRef<HTMLDivElement>(null)
  const loaded = useRef(onLoaded)
  useEffect(() => {
    loaded.current = onLoaded
  }, [onLoaded])

  useEffect(() => {
    if (!alertId) return
    let current = true
    setError(null)
    apiRequest<T>(config.endpoints.alertDetail(encodeURIComponent(alertId)))
      .then((alert) => {
        if (!current) return
        // On a phone the details are below the list.
        const panel = place.current?.parentElement
        loaded.current(alert)
        requestAnimationFrame(() => panel?.scrollIntoView?.({ block: "nearest" }))
      })
      .catch((e) => {
        if (current) setError(e)
      })
    return () => {
      current = false
    }
  }, [alertId])

  if (!alertId) return children
  return (
    <div ref={place}>
      {error === null ? (
        <LoadingState label="Alarm yükleniyor..." />
      ) : (
        <p role="alert" className="text-sm text-red-400">
          {error instanceof ApiError && error.status === 404
            ? `${alertId} numaralı alarm bulunamadı.`
            : describeError(error)}
        </p>
      )}
    </div>
  )
}
