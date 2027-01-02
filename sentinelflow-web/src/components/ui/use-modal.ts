import { useEffect, type RefObject } from "react"

const CONTROLS = ["button", "input", "select", "textarea"]
  .map((tag) => `${tag}:not(:disabled)`)
  .concat("a[href]")
  .join(", ")

/**
 * Keyboard behaviour of a `role="dialog"` element: focus moves into it, Tab stays
 * in it, Escape calls `onClose`, and the control that opened it gets the focus back.
 *
 * It listens on the document: while a request runs, the focused button is disabled
 * and the focus is on no element of the dialog.
 */
export function useModal(dialog: RefObject<HTMLElement | null>, onClose: () => void): void {
  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null
    dialog.current?.focus()
    return () => opener?.focus()
  }, [dialog])

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.stopPropagation()
        onClose()
      }
      if (event.key !== "Tab") return
      const controls = [...(dialog.current?.querySelectorAll<HTMLElement>(CONTROLS) ?? [])]
      const at = controls.indexOf(document.activeElement as HTMLElement)
      // Inside, the browser moves the focus; the ends and everything outside are ours.
      if (at > 0 && at < controls.length - 1) return
      if (at === 0 && !event.shiftKey && controls.length > 1) return
      if (at > 0 && event.shiftKey) return
      event.preventDefault()
      controls.at(event.shiftKey ? -1 : 0)?.focus()
    }
    document.addEventListener("keydown", onKeyDown, true)
    return () => document.removeEventListener("keydown", onKeyDown, true)
  }, [dialog, onClose])
}
