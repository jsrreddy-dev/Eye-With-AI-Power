import { useEffect, useRef } from 'react'
import { X } from 'lucide-react'

/** Native <dialog>: focus trapping and Escape come from the browser. */
export default function Dialog({ open, title, onClose, wide, children }) {
  const ref = useRef(null)
  useEffect(() => {
    const d = ref.current
    if (!d) return
    if (open && !d.open) d.showModal()
    if (!open && d.open) d.close()
  }, [open])
  return (
    <dialog ref={ref} className={`dialog ${wide ? 'wide' : ''}`} onClose={onClose} aria-label={title}
      onMouseDown={(e) => { if (e.target === ref.current) onClose() }}>
      {open && (
        <div className="dialog-inner">
          <header>
            <h2>{title}</h2>
            <button className="icon" onClick={onClose} aria-label="Close"><X size={18} /></button>
          </header>
          <div className="dialog-body">{children}</div>
        </div>
      )}
    </dialog>
  )
}
