import { useRef, useState } from "react"
import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { describe, expect, it } from "vitest"

import { useModal } from "./use-modal"

function Dialog({ onClose }: { onClose: () => void }) {
  const [sending, setSending] = useState(false)
  const dialog = useRef<HTMLDivElement>(null)
  useModal(dialog, () => {
    if (!sending) onClose()
  })
  return (
    <div ref={dialog} role="dialog" tabIndex={-1}>
      <input type="radio" name="r" aria-label="seçilmemiş" />
      <input type="radio" name="r" aria-label="ilk" defaultChecked disabled={sending} />
      <input aria-label="orta" />
      <button disabled={sending} onClick={() => setSending(true)}>
        son
      </button>
    </div>
  )
}

function Page() {
  const [open, setOpen] = useState(false)
  return (
    <>
      <button onClick={() => setOpen(true)}>aç</button>
      {open && <Dialog onClose={() => setOpen(false)} />}
      <a href="/arka">arka</a>
    </>
  )
}

const focused = () => document.activeElement?.getAttribute("aria-label") ?? document.activeElement?.textContent

describe("useModal", () => {
  it("keeps the focus inside in both directions and gives it back", async () => {
    const user = userEvent.setup()
    render(<Page />)
    await user.click(screen.getByRole("button", { name: "aç" }))
    expect(screen.getByRole("dialog")).toHaveFocus()

    const forward = []
    for (let i = 0; i < 4; i++) {
      await user.tab()
      forward.push(focused())
    }
    expect(forward).toEqual(["ilk", "orta", "son", "ilk"])
    const back = []
    for (let i = 0; i < 3; i++) {
      await user.tab({ shift: true })
      back.push(focused())
    }
    expect(back).toEqual(["son", "orta", "ilk"])

    await user.keyboard("{Escape}")
    expect(screen.queryByRole("dialog")).toBeNull()
    expect(screen.getByRole("button", { name: "aç" })).toHaveFocus()
  })

  it("stays closed to the page behind while a request runs", async () => {
    const user = userEvent.setup()
    render(<Page />)
    await user.click(screen.getByRole("button", { name: "aç" }))
    await user.click(screen.getByRole("button", { name: "son" }))
    ;(document.activeElement as HTMLElement).blur() // as browsers do with a disabled button
    await user.tab()
    expect(focused()).toBe("orta")
    await user.tab()
    expect(focused()).toBe("orta")
    await user.keyboard("{Escape}")
    expect(screen.getByRole("dialog")).toBeInTheDocument()
  })
})
