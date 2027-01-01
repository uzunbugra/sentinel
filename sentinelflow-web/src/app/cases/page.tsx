"use client"

import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { Header } from "@/components/layout/header"
import { CsvButton } from "@/components/ui/csv-button"
import { useAuth } from "@/contexts/auth-context"
import { useWebSocket } from "@/hooks/use-websocket"
import { apiRequest } from "@/lib/auth"
import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "@/components/ui/request-state"
import {
  FolderKanban,
  RefreshCw,
  ChevronRight,
  Clock,
  User,
  AlertTriangle,
} from "lucide-react"
import { keyboardFocusWithin } from "@/components/ui/keyboard-focus"
import { cn } from "@/lib/utils"

import Link from "next/link"
import { formatCaseAmounts, type Case } from "@/lib/cases"
import { formatDate } from "@/lib/datetime"
import { statusConfig, priorityColors } from "@/components/cases/case-labels"

interface CasesResponse {
  total: number
  page: number
  page_size: number
  cases: Case[]
}

interface CaseStats {
  total: number
  open: number
  closed: number
}

import { config } from "@/lib/config"

// The status filter value for every case that is not resolved or closed
const OPEN = "open"

export default function CasesPage() {
  const { isConnected } = useWebSocket()
  const username = useAuth().user?.username
  
  const [cases, setCases] = useState<Case[]>([])
  const [loading, setLoading] = useState(true)
  const [listError, setListError] = useState<unknown>(null)
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [pageSize] = useState(20)
  
  // Filters
  const [statusFilter, setStatusFilter] = useState<string | null>(null)
  const [priorityFilter, setPriorityFilter] = useState<string | null>(null)
  const [onlyMine, setOnlyMine] = useState(false)
  const filters = useMemo(() => ({
    status: statusFilter === OPEN ? null : statusFilter,
    is_open: statusFilter === OPEN ? "true" : null,
    priority: priorityFilter,
    assigned_to: onlyMine && username ? username : null,
  }), [statusFilter, priorityFilter, onlyMine, username])
  
  // Stats
  const [stats, setStats] = useState<CaseStats | null>(null)
  const [statsError, setStatsError] = useState<unknown>(null)
  
  // A slow answer for the previous filter or page must not replace the next one.
  const lastRequest = useRef(0)
  const fetchCases = useCallback(async () => {
    const request = ++lastRequest.current
    setLoading(true)
    setListError(null)
    try {
      const params = new URLSearchParams({
        page: page.toString(),
        page_size: pageSize.toString(),
      })
      
      for (const [name, value] of Object.entries(filters)) if (value) params.append(name, value)
      
      const data = await apiRequest<CasesResponse>(`${config.endpoints.cases}?${params}`)
      if (request !== lastRequest.current) return
      setCases(data.cases)
      setTotal(data.total)
    } catch (e) {
      if (request === lastRequest.current) setListError(e)
    } finally {
      if (request === lastRequest.current) setLoading(false)
    }
  }, [page, pageSize, filters])
  
  const fetchStats = useCallback(async () => {
    setStatsError(null)
    try {
      setStats(await apiRequest<CaseStats>(`${config.endpoints.cases}/stats`))
    } catch (e) {
      setStatsError(e)
    }
  }, [])
  
  const reload = useCallback(() => {
    void fetchCases()
    void fetchStats()
  }, [fetchCases, fetchStats])
  useEffect(reload, [reload])
  
  const totalPages = Math.ceil(total / pageSize)
  
  return (
    <div className={cn("min-h-screen lg:h-screen flex flex-col bg-[#09090B]", keyboardFocusWithin)}>
      <Header isConnected={isConnected} />
      
      <main className="flex-1 max-lg:min-w-0 p-6 lg:overflow-hidden">
        <div className="lg:h-full flex flex-col gap-4">
          {/* Title and actions */}
          <div className="flex flex-wrap items-center justify-between gap-3 lg:flex-nowrap lg:gap-0">
            <div className="flex items-center gap-3">
              <FolderKanban className="h-6 w-6 text-blue-400" />
              <h1 className="text-2xl font-bold text-white">Vakalar</h1>
              <span className="px-2 py-0.5 text-sm bg-zinc-800 text-zinc-400 rounded-full">
                {total} toplam
              </span>
            </div>
            
            <div className="flex max-lg:min-w-0 flex-wrap items-center gap-3 lg:flex-nowrap">
              {/* Status filter */}
              <select
                aria-label="Durum filtresi"
                value={statusFilter || ""}
                onChange={(e) => { setStatusFilter(e.target.value || null); setPage(1) }}
                className="bg-zinc-900 border border-zinc-800 text-zinc-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-blue-500"
              >
                <option value="">Tüm Durumlar</option>
                <option value={OPEN}>Açık olanlar</option>
                <option value="new">Yeni</option>
                <option value="triage">Triage</option>
                <option value="investigating">İnceleniyor</option>
                <option value="escalated">Üst Seviye</option>
                <option value="pending_info">Bilgi Bekleniyor</option>
                <option value="resolved_true_positive">Doğru Tespit</option>
                <option value="resolved_false_positive">Yanlış Alarm</option>
                <option value="closed">Kapatıldı</option>
              </select>
              
              {/* Priority filter */}
              <select
                aria-label="Öncelik filtresi"
                value={priorityFilter || ""}
                onChange={(e) => { setPriorityFilter(e.target.value || null); setPage(1) }}
                className="bg-zinc-900 border border-zinc-800 text-zinc-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-blue-500"
              >
                <option value="">Tüm Öncelikler</option>
                <option value="P1">P1 - Kritik</option>
                <option value="P2">P2 - Yüksek</option>
                <option value="P3">P3 - Orta</option>
                <option value="P4">P4 - Düşük</option>
              </select>
              
              <label className="flex items-center gap-2 whitespace-nowrap text-sm text-zinc-300">
                <input
                  type="checkbox"
                  checked={onlyMine}
                  onChange={(e) => { setOnlyMine(e.target.checked); setPage(1) }}
                  className="h-4 w-4"
                />
                Bana atanan
              </label>
              
              <button
                aria-label="Yenile"
                disabled={loading}
                onClick={reload}
                className="p-2 bg-zinc-900 border border-zinc-800 rounded-lg text-zinc-400 hover:text-white transition-colors disabled:cursor-not-allowed"
              >
                <RefreshCw className={cn("h-5 w-5", loading && "animate-spin")} />
              </button>
              <CsvButton list="cases" filters={filters} />
            </div>
          </div>
          
          {/* Stats row */}
          {stats && (
            <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
              <div className="bg-zinc-900/50 border border-zinc-800 rounded-xl p-4">
                <p className="text-sm text-zinc-500">Toplam</p>
                <p className="text-2xl font-bold text-white">{stats.total}</p>
              </div>
              <div className="bg-zinc-900/50 border border-zinc-800 rounded-xl p-4">
                <p className="text-sm text-zinc-500">Açık</p>
                <p className="text-2xl font-bold text-yellow-400">{stats.open}</p>
              </div>
              <div className="bg-zinc-900/50 border border-zinc-800 rounded-xl p-4">
                <p className="text-sm text-zinc-500">Çözümlenen</p>
                <p className="text-2xl font-bold text-emerald-400">{stats.closed}</p>
              </div>
              <div className="bg-zinc-900/50 border border-zinc-800 rounded-xl p-4">
                <p className="text-sm text-zinc-500">Çözüm Oranı</p>
                <p className="text-2xl font-bold text-blue-400">
                  {stats.total > 0 ? ((stats.closed / stats.total) * 100).toFixed(0) : 0}%
                </p>
              </div>
            </div>
          )}
          {!stats && statsError !== null && (
            <div className="flex items-center gap-2 text-xs text-zinc-500">
              <AlertTriangle className="h-3.5 w-3.5" />
              <span>İstatistikler yüklenemedi</span>
            </div>
          )}
          
          {/* Cases list */}
          <div className="max-lg:min-w-0 lg:flex-1 bg-zinc-900/50 border border-zinc-800 rounded-xl overflow-hidden flex flex-col">
            <div className="lg:flex-1 lg:overflow-auto">
              {loading && cases.length === 0 ? (
                <LoadingState label="Vakalar yükleniyor..." />
              ) : cases.length === 0 && listError ? (
                <ErrorState error={listError} onRetry={fetchCases} />
              ) : cases.length === 0 ? (
                <EmptyState message="Vaka bulunamadı" />
              ) : (
                <div className="divide-y divide-zinc-800">
                  {cases.map((caseItem) => {
                    const statusInfo = statusConfig[caseItem.status] || statusConfig.new
                    const StatusIcon = statusInfo.icon
                    
                    return (
                      <Link
                        key={caseItem.case_id}
                        href={`/cases/${caseItem.case_id}`}
                        className="block p-4 hover:bg-zinc-800/50 transition-colors cursor-pointer"
                      >
                        <div className="flex items-start justify-between gap-4">
                          <div className="flex-1 min-w-0">
                            <div className="flex max-lg:flex-wrap items-center gap-2 mb-1">
                              <span className={cn(
                                "px-2 py-0.5 text-xs font-medium rounded",
                                priorityColors[caseItem.priority]
                              )}>
                                {caseItem.priority}
                              </span>
                              <span className={cn(
                                "px-2 py-0.5 text-xs font-medium rounded border flex items-center gap-1",
                                statusInfo.color
                              )}>
                                <StatusIcon className="w-3 h-3" />
                                {statusInfo.label}
                              </span>
                              {caseItem.sla_breached && (
                                <span className="px-2 py-0.5 text-xs font-medium rounded bg-red-500/20 text-red-400">
                                  SLA İhlali
                                </span>
                              )}
                            </div>
                            
                            <h3 className="text-sm font-medium text-white truncate">
                              {caseItem.title}
                            </h3>
                            
                            <div className="flex max-lg:flex-wrap items-center gap-4 mt-2 text-xs text-zinc-500">
                              <span className="font-mono">{caseItem.case_id}</span>
                              <span>{caseItem.alert_count} alarm</span>
                              <span className="font-mono">
                                {formatCaseAmounts(caseItem)}
                              </span>
                              {caseItem.assigned_to && (
                                <span className="flex items-center gap-1">
                                  <User className="w-3 h-3" />
                                  {caseItem.assigned_to}
                                </span>
                              )}
                              <span className="flex items-center gap-1">
                                <Clock className="w-3 h-3" />
                                {formatDate(caseItem.created_at)}
                              </span>
                            </div>
                          </div>
                          
                          <ChevronRight className="w-5 h-5 text-zinc-600 flex-shrink-0" />
                        </div>
                      </Link>
                    )
                  })}
                </div>
              )}
            </div>
            
            {/* Pagination */}
            {totalPages > 1 && (
              <nav aria-label="Sayfalama" className="flex max-lg:flex-wrap items-center justify-between gap-y-2 px-4 py-3 border-t border-zinc-800 bg-zinc-900/80">
                <span className="text-sm text-zinc-500">
                  Sayfa {page} / {totalPages}
                </span>
                <div className="flex gap-2">
                  <button
                    onClick={() => setPage((p) => Math.max(1, p - 1))}
                    disabled={page === 1}
                    className="px-3 py-1.5 text-sm bg-zinc-800 text-zinc-300 rounded-lg disabled:opacity-50 disabled:cursor-not-allowed"
                  >
                    Önceki
                  </button>
                  <button
                    onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                    disabled={page === totalPages}
                    className="px-3 py-1.5 text-sm bg-zinc-800 text-zinc-300 rounded-lg disabled:opacity-50 disabled:cursor-not-allowed"
                  >
                    Sonraki
                  </button>
                </div>
              </nav>
            )}
          </div>
        </div>
      </main>
    </div>
  )
}
