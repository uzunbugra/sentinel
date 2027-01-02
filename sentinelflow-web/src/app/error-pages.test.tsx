import { render, screen } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"
import PageError from "./error"
import NotFound from "./not-found"

describe("hata sayfaları", () => {
  it("olmayan adreste panoya dönüş gösterir", () => {
    render(<NotFound />)
    expect(screen.getByRole("heading", { name: "Sayfa bulunamadı" })).toBeInTheDocument()
    expect(screen.getByRole("link", { name: "Panoya git" })).toHaveAttribute("href", "/dashboard")
  })

  it("sayfa çökünce yenilemeyi önerir ve hatayı konsola yazar", () => {
    const log = vi.spyOn(console, "error").mockImplementation(() => {})
    const error = new Error("Failed to load chunk")
    render(<PageError error={error} />)
    expect(screen.getByRole("button", { name: "Sayfayı yenile" })).toBeInTheDocument()
    expect(document.body).not.toHaveTextContent("chunk")
    expect(log).toHaveBeenCalledWith(error)
    log.mockRestore()
  })
})
