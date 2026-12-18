import { useCallback, useEffect, useRef, useState } from 'react'
import { t } from '../i18n.js'

// A confirmation dialog in the site's own style (instead of the browser's confirm()).
// const [confirm, dialog] = useConfirm(); render {dialog}; then `if (await confirm({...})) ...`
// <dialog>.showModal() keeps focus inside, makes the page behind inert and closes on Esc.
export function useConfirm() {
  const [ask, setAsk] = useState(null) // { title, text, action, resolve }
  const confirm = useCallback((opts) => new Promise((resolve) => setAsk({ ...opts, resolve })), [])
  const done = (yes) => {
    ask?.resolve(yes)
    setAsk(null)
  }
  return [confirm, ask && <ConfirmDialog {...ask} onDone={done} />]
}

function ConfirmDialog({ title, text, action, tone, onDone }) {
  const ref = useRef(null)
  useEffect(() => {
    const d = ref.current
    d.showModal()
    d.querySelector('.cancel')?.focus() // the safe choice has focus first
    return () => d.open && d.close()
  }, [])
  return (
    <dialog ref={ref} className="confirm" aria-labelledby="confirm-title" aria-describedby="confirm-text"
      // stopPropagation: a dialog opened from another dialog (the viewer) must not close that one too
      onCancel={(e) => { e.preventDefault(); e.stopPropagation(); onDone(false) }}
      onKeyDown={(e) => e.stopPropagation()}
      onClick={(e) => { if (e.target === ref.current) onDone(false) }}>
      <h2 id="confirm-title">{title}</h2>
      {text && <p id="confirm-text" className="muted">{text}</p>}
      <div className="actions">
        <button className="btn cancel" onClick={() => onDone(false)}>{t('Cancel')}</button>
        <button className={`btn ${tone === 'accent' ? 'accent' : 'danger-fill'}`} onClick={() => onDone(true)}>{action || t('Delete')}</button>
      </div>
    </dialog>
  )
}
