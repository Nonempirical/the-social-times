import { useEffect, useId, useRef, useState } from 'react'

// Dropdown that looks like the buttons, also when it is open (browsers don't let you style their own list).
// options: [[value, label], …]
export default function Select({ value, options, onChange, className = '', id, 'aria-label': label }) {
  const [open, setOpen] = useState(false)
  const [at, setAt] = useState(0) // highlighted option
  const root = useRef(null)
  const list = useRef(null)
  const typed = useRef({ text: '', time: 0 })
  const uid = useId()
  const current = Math.max(0, options.findIndex(([v]) => v === value))

  useEffect(() => {
    if (!open) return
    const outside = (e) => !root.current.contains(e.target) && setOpen(false)
    window.addEventListener('pointerdown', outside)
    return () => window.removeEventListener('pointerdown', outside)
  }, [open])
  useEffect(() => {
    if (open) list.current.children[at]?.scrollIntoView({ block: 'nearest', behavior: 'instant' })
  }, [open, at])

  const show = () => {
    setAt(current)
    setOpen(true)
  }
  const pick = (i) => {
    setOpen(false)
    if (i !== current) onChange(options[i][0])
  }
  const key = (e) => {
    const move = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: options.length - 1 }[e.key]
    if (move !== undefined) {
      e.preventDefault()
      if (open) setAt(Math.max(0, Math.min(options.length - 1, move)))
      else show()
    } else if (open && (e.key === 'Enter' || e.key === ' ')) {
      e.preventDefault()
      pick(at)
    } else if (open && e.key === 'Escape') {
      e.preventDefault()
      setOpen(false)
    } else if (e.key === 'Tab') {
      setOpen(false)
    } else if (e.key.length === 1 && e.key !== ' ' && !e.metaKey && !e.ctrlKey) {
      const now = Date.now()
      typed.current = { text: (now - typed.current.time < 700 ? typed.current.text : '') + e.key.toLowerCase(), time: now }
      const i = options.findIndex(([, l]) => l.toLowerCase().startsWith(typed.current.text))
      if (i >= 0) {
        if (!open) setOpen(true)
        setAt(i)
      }
    }
  }

  return (
    <div className={`select ${className}`} ref={root}>
      <button type="button" className="btn" id={id} role="combobox" aria-label={label} aria-haspopup="listbox" aria-expanded={open}
        aria-controls={`${uid}l`} aria-activedescendant={open ? `${uid}${at}` : undefined}
        onClick={(e) => {
          e.currentTarget.focus() // Safari doesn't focus a clicked button
          open ? setOpen(false) : show()
        }} onKeyDown={key} onBlur={() => setOpen(false)}>
        <span>{options[current]?.[1]}</span><span aria-hidden className="caret">▾</span>
      </button>
      {open && (
        <ul role="listbox" id={`${uid}l`} ref={list} aria-label={label} onPointerDown={(e) => e.preventDefault()} onMouseDown={(e) => e.preventDefault()}>
          {options.map(([v, l], i) => (
            <li key={v} id={`${uid}${i}`} role="option" aria-selected={i === current} className={i === at ? 'at' : ''}
              onPointerEnter={() => setAt(i)} onClick={() => pick(i)}>{l}</li>
          ))}
        </ul>
      )}
    </div>
  )
}
