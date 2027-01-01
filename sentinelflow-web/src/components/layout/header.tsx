"use client"

import { useEffect, useState } from "react"
import Link from "next/link"
import { config } from "@/lib/config"
import { Shield, LogOut, User, ShieldAlert, FolderKanban, LayoutDashboard, Calculator, UserSearch, Users, Network } from "lucide-react"
import { useAuth } from "@/contexts/auth-context"
import { canWrite, hasRole } from "@/lib/auth"
import { ChangePasswordButton } from "./change-password-dialog"

export function Header({ isConnected = false }: { isConnected?: boolean }) {
  const { user, logout, isAuthenticated } = useAuth()
  const [time, setTime] = useState("")

  useEffect(() => {
    const updateTime = () => {
      const now = new Date()
      setTime(now.toLocaleTimeString("en-GB", { 
        hour: "2-digit", 
        minute: "2-digit",
        timeZoneName: "short"
      }))
    }
    
    updateTime()
    const interval = setInterval(updateTime, 1000)
    return () => clearInterval(interval)
  }, [])

  return (
    <header className="min-h-14 flex-wrap gap-3 p-4 xl:h-14 xl:flex-nowrap xl:gap-4 xl:px-6 xl:py-0 border-b border-zinc-800 bg-zinc-900/50 backdrop-blur-sm flex items-center justify-between">
      {/* Logo & Nav */}
      <div className="flex min-w-0 flex-wrap items-center gap-3 xl:flex-nowrap xl:gap-6">
        <Link href="/" className="flex items-center gap-3">
          <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-indigo-500/10 border border-indigo-500/20">
            <Shield className="w-4 h-4 text-indigo-400" />
          </div>
          <span className="text-[15px] font-semibold tracking-tight text-zinc-100">
            SentinelFlow
          </span>
        </Link>
        
        {/* Navigation */}
        {isAuthenticated && (
          <nav aria-label="Ana gezinme" className="flex flex-wrap items-center gap-1 xl:flex-nowrap">
            <Link
              href="/dashboard"
              className="flex items-center gap-1.5 px-2 py-1.5 whitespace-nowrap text-sm text-zinc-400 hover:text-white hover:bg-zinc-800 rounded-lg transition-colors"
            >
              <LayoutDashboard className="w-4 h-4 shrink-0" />
              Pano
            </Link>
            <Link
              href="/alerts"
              className="flex items-center gap-1.5 px-2 py-1.5 whitespace-nowrap text-sm text-zinc-400 hover:text-white hover:bg-zinc-800 rounded-lg transition-colors"
            >
              <ShieldAlert className="w-4 h-4 shrink-0" />
              Alarmlar
            </Link>
            <Link
              href="/cases"
              className="flex items-center gap-1.5 px-2 py-1.5 whitespace-nowrap text-sm text-zinc-400 hover:text-white hover:bg-zinc-800 rounded-lg transition-colors"
            >
              <FolderKanban className="w-4 h-4 shrink-0" />
              Vakalar
            </Link>
            {config.features.enableNetworkGraph && (
              <Link
                href="/graph"
                className="flex items-center gap-1.5 px-2 py-1.5 whitespace-nowrap text-sm text-zinc-400 hover:text-white hover:bg-zinc-800 rounded-lg transition-colors"
              >
                <Network className="w-4 h-4 shrink-0" />
                Ağ grafiği
              </Link>
            )}
            {canWrite(user) && (
              <Link
                href="/score"
                className="flex items-center gap-1.5 px-2 py-1.5 whitespace-nowrap text-sm text-zinc-400 hover:text-white hover:bg-zinc-800 rounded-lg transition-colors"
              >
                <Calculator className="w-4 h-4 shrink-0" />
                Skorlama
              </Link>
            )}
            {canWrite(user) && (
              <Link
                href="/kyc"
                className="flex items-center gap-1.5 px-2 py-1.5 whitespace-nowrap text-sm text-zinc-400 hover:text-white hover:bg-zinc-800 rounded-lg transition-colors"
              >
                <UserSearch className="w-4 h-4 shrink-0" />
                Müşteri taraması
              </Link>
            )}
            {hasRole(user, "admin") && (
              <Link
                href="/users"
                className="flex items-center gap-1.5 px-2 py-1.5 whitespace-nowrap text-sm text-zinc-400 hover:text-white hover:bg-zinc-800 rounded-lg transition-colors"
              >
                <Users className="w-4 h-4 shrink-0" />
                Kullanıcılar
              </Link>
            )}
          </nav>
        )}
      </div>

      {/* Right side */}
      <div className="flex min-w-0 flex-wrap items-center gap-3 xl:flex-nowrap xl:gap-4">
        {/* Status */}
        <div className="flex items-center gap-2">
          <div className={`w-1.5 h-1.5 rounded-full ${isConnected ? "bg-emerald-400 animate-subtle-pulse" : "bg-zinc-500"}`} />
          <span className="text-xs font-medium text-zinc-400">
            {isConnected ? "Online" : "Offline"}
          </span>
        </div>

        {/* Time */}
        <span className="hidden sm:inline xl:hidden 2xl:inline text-xs font-mono text-zinc-500 tabular-nums">
          {time}
        </span>
        
        {/* User menu */}
        {isAuthenticated && user && (
          <div className="flex max-xl:min-w-0 items-center gap-3 pl-3 border-l border-zinc-800">
            <div className="flex max-xl:min-w-0 items-center gap-2">
              <div className="w-7 h-7 rounded-full bg-blue-500/20 flex items-center justify-center">
                <User className="w-3.5 h-3.5 text-blue-400" />
              </div>
              <div className="text-xs max-xl:min-w-0 max-xl:break-words">
                <p className="text-zinc-300 font-medium">{user.full_name}</p>
                <p className="text-zinc-600">{user.role}</p>
              </div>
            </div>
            <ChangePasswordButton />
            <button
              onClick={logout}
              className="p-1.5 text-zinc-500 hover:text-red-400 hover:bg-zinc-800 rounded-lg transition-colors"
              title="Çıkış"
              aria-label="Çıkış yap"
            >
              <LogOut className="w-4 h-4" />
            </button>
          </div>
        )}
      </div>
    </header>
  )
}
