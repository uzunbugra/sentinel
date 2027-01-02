import type { ReactNode } from "react"

interface FullPageMessageProps {
  title: string
  text: string
  children: ReactNode
}

/** A page that shows nothing but a message and what to do next. */
export function FullPageMessage({ title, text, children }: FullPageMessageProps) {
  return (
    <main className="flex min-h-screen flex-col items-center justify-center gap-4 bg-[#09090B] p-8 text-center">
      <h1 className="text-xl font-semibold text-white">{title}</h1>
      <p className="max-w-md text-sm text-zinc-400">{text}</p>
      <div className="flex gap-3">{children}</div>
    </main>
  )
}

export const messageAction =
  "rounded-lg border border-zinc-700 bg-zinc-800 px-4 py-2 text-sm text-zinc-200 transition-colors hover:bg-zinc-700 hover:text-white"
