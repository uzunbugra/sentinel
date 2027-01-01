import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import userEvent from "@testing-library/user-event"
import { render, screen } from "@testing-library/react"

// Capture the props the graph stub receives so we can assert data flow.
const graphProps: { graphData?: { nodes: unknown[]; links: unknown[] } } = {}
vi.mock("next/dynamic", () => ({
  default: () => {
    const Stub = (props: Record<string, unknown>) => {
      graphProps.graphData = props.graphData as { nodes: unknown[]; links: unknown[] }
      return <div data-testid="force-graph-stub" />
    }
    return Stub
  },
}))

import { realGraph } from "@/test/graph-fixtures"
import { NetworkGraph } from "./network-graph"

beforeEach(() => {
  graphProps.graphData = undefined
  vi.stubGlobal("ResizeObserver", class {
    observe() {}
    unobserve() {}
    disconnect() {}
  })
  Object.defineProperty(HTMLElement.prototype, "clientWidth", { configurable: true, get: () => 800 })
  Object.defineProperty(HTMLElement.prototype, "clientHeight", { configurable: true, get: () => 600 })
})

afterEach(() => {
  vi.unstubAllGlobals()
  delete (HTMLElement.prototype as any).clientWidth
  delete (HTMLElement.prototype as any).clientHeight
})

describe("NetworkGraph", () => {
  it("draws the data it is given and asks the parent to refresh", async () => {
    const onRefresh = vi.fn()
    render(<NetworkGraph data={realGraph} onRefresh={onRefresh} />)

    expect(screen.getByText("3 düğüm")).toBeInTheDocument()
    expect(graphProps.graphData).toBe(realGraph)

    await userEvent.click(screen.getByRole("button", { name: "Yenile" }))
    expect(onRefresh).toHaveBeenCalledOnce()
  })

  it("shows the empty state when there is no data and skips the graph", () => {
    render(<NetworkGraph data={{ nodes: [], links: [] }} />)

    expect(screen.getByText("Henüz işlem verisi yok")).toBeInTheDocument()
    expect(screen.queryByTestId("force-graph-stub")).not.toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Yenile" })).toBeDisabled()
  })
})
