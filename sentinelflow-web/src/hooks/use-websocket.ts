"use client"

import { useCallback, useEffect, useRef, useState } from "react"
import { expireSession, getToken, renewAccessToken } from "@/lib/auth"
import { config, getWsUrl } from "@/lib/config"
import type { AlertEvidence } from "@/lib/ml"

// The API broadcasts the full stored alert (`Alert.model_dump`); fields past
// the first block are optional so older payloads still parse.
type Alert = {
    alert_id: string
    fraud_type: string
    severity: "low" | "medium" | "high" | "critical"
    confidence: number
    description: string
    detected_at: string
    amount: number
    sender_iban?: string
    receiver_iban?: string
    transaction_id?: string
    sender_name?: string
    sender_city?: string
    receiver_name?: string
    receiver_city?: string
    currency?: string
    title?: string
    is_dismissed?: boolean
    case_id?: string | null
    evidence?: AlertEvidence[]
}

type WebSocketStatus = "connecting" | "connected" | "disconnected" | "error"

// Close code of /ws/alerts for a missing, invalid or expired token
// (WS_CLOSE_UNAUTHORIZED in src/sentinelflow/api/websocket.py).
const WS_CLOSE_UNAUTHORIZED = 4401
const MAX_RECONNECT_DELAY = 30000

/**
 * Live alert stream. The access token goes in the first message, never in the
 * URL (URLs end up in proxy logs); the stream is "connected" only once the
 * server has accepted it. When the server closes an expired session the token
 * is renewed like a REST 401 and the stream reconnects.
 */
export function useWebSocket(urlOverride?: string) {
    const [status, setStatus] = useState<WebSocketStatus>("disconnected")
    const [alerts, setAlerts] = useState<Alert[]>([])
    const [reconnectAttempts, setReconnectAttempts] = useState(0)
    const reconnectNow = useRef<() => void>(() => {})

    useEffect(() => {
        let socket: WebSocket | null = null
        let timer: ReturnType<typeof setTimeout> | undefined
        let attempts = 0
        // Set after a renewed token; a second refusal in a row ends the session
        // instead of refreshing forever.
        let renewed = false
        let disposed = false

        const updateAttempts = (value: number) => {
            attempts = value
            setReconnectAttempts(value)
        }

        const scheduleReconnect = () => {
            const delay = Math.min(
                config.ui.wsReconnectDelay * Math.pow(2, attempts),
                MAX_RECONNECT_DELAY
            )
            updateAttempts(attempts + 1)
            timer = setTimeout(connect, delay)
        }

        const renewAndReconnect = async (rejected: string) => {
            if (renewed) {
                expireSession()
                return
            }
            try {
                const token = await renewAccessToken(rejected)
                if (disposed) return
                if (!token) {
                    expireSession()
                    return
                }
                renewed = true
                connect()
            } catch {
                // The API is unreachable: keep the session and try again later.
                if (!disposed) scheduleReconnect()
            }
        }

        const dropSocket = () => {
            clearTimeout(timer)
            if (!socket) return
            socket.onopen = socket.onmessage = socket.onclose = socket.onerror = null
            socket.close()
            socket = null
        }

        function connect() {
            dropSocket()
            const token = getToken()
            if (!token) {
                // Signed out; AuthProvider is already leaving for /login.
                setStatus("disconnected")
                return
            }

            setStatus("connecting")
            let current: WebSocket
            try {
                // Resolved here, in the browser: in same-origin mode the address
                // comes from window.location.
                current = new WebSocket(urlOverride ?? getWsUrl(config.endpoints.wsAlerts))
            } catch (e) {
                console.error("WebSocket Connection Failed", e)
                setStatus("error")
                scheduleReconnect()
                return
            }
            socket = current

            current.onopen = () => current.send(JSON.stringify({ type: "auth", token }))

            current.onmessage = (event) => {
                try {
                    const data = JSON.parse(event.data)
                    if (data.type === "connection") {
                        renewed = false
                        updateAttempts(0)
                        setStatus("connected")
                    } else if (data.alert_id) {
                        setAlerts((prev) => [data, ...prev].slice(0, config.ui.maxAlertsInFeed))
                    }
                } catch (e) {
                    console.error("Failed to parse WebSocket message", e)
                }
            }

            current.onclose = (event) => {
                socket = null
                setStatus("disconnected")
                if (event.code === WS_CLOSE_UNAUTHORIZED) {
                    void renewAndReconnect(token)
                } else {
                    scheduleReconnect()
                }
            }

            // A close event always follows and schedules the reconnect.
            current.onerror = () => setStatus("error")
        }

        reconnectNow.current = () => {
            updateAttempts(0)
            connect()
        }
        connect()

        const pingInterval = setInterval(() => {
            if (socket?.readyState === WebSocket.OPEN) socket.send("ping")
        }, config.ui.wsPingInterval)

        return () => {
            disposed = true
            reconnectNow.current = () => {}
            clearInterval(pingInterval)
            dropSocket()
        }
    }, [urlOverride])

    const reconnect = useCallback(() => reconnectNow.current(), [])

    return { status, isConnected: status === "connected", alerts, reconnect, reconnectAttempts }
}
