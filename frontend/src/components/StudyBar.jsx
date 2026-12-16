import { useEffect, useRef, useState } from 'react'
import { api } from '../api.js'
import { t } from '../i18n.js'

// User Study II moderator control, docked at the left or right edge and styled apart from the product.
// It can be dragged by its grip to the other side or up and down; it always snaps to an edge (an outline
// shows where it will land) and the place is kept in this browser. Keyboard: on the grip, ← → change
// the side and ↑ ↓ move it.
// Shows the step only (no version names, so participants aren't primed). Moving on clears the
// preferences (prompt, levels, checkboxes) but keeps the creators.
export default function StudyBar({ user, setUser }) {
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const { step } = user.study
  const [dock, setDock] = useState(loadDock)
  const [drag, setDrag] = useState(null) // { x, y, dx, dy } while dragging
  const [snap, setSnap] = useState(null) // { left, top } while gliding to the edge after a drag
  const box = useRef(null)
  useEffect(() => localStorage.setItem('st_studybar', JSON.stringify(dock)), [dock])
  useEffect(() => { // stay on screen when the window gets smaller
    const fit = () => setDock((d) => ({ ...d, y: clampY(d.y) }))
    addEventListener('resize', fit)
    return () => removeEventListener('resize', fit)
  }, [])

  const target = drag && { side: drag.x < innerWidth / 2 ? 'left' : 'right', y: clampY(drag.y - drag.dy + (box.current?.offsetHeight || 0) / 2) }
  const start = (e) => {
    if (e.button !== 0) return
    const r = box.current.getBoundingClientRect()
    e.currentTarget.setPointerCapture(e.pointerId)
    setDrag({ x: e.clientX, y: e.clientY, dx: e.clientX - r.left, dy: e.clientY - r.top })
  }
  const move = (e) => drag && setDrag({ ...drag, x: e.clientX, y: e.clientY })
  const end = () => {
    if (!drag) return
    const w = box.current.offsetWidth
    setDock(target)
    setDrag(null)
    setSnap({ left: target.side === 'left' ? 0 : innerWidth - w, top: target.y })
    setTimeout(() => setSnap(null), 260) // then hand over to the docked position
  }
  const key = (e) => {
    const k = { ArrowLeft: { side: 'left' }, ArrowRight: { side: 'right' }, ArrowUp: { y: clampY(dock.y - 40) }, ArrowDown: { y: clampY(dock.y + 40) } }[e.key]
    if (!k) return
    e.preventDefault()
    setDock({ ...dock, ...k })
  }
  const style = drag ? { left: drag.x - drag.dx, top: drag.y - drag.dy, transform: 'none' }
    : snap ? { left: snap.left, right: 'auto', top: snap.top }
      : { top: dock.y }
  const go = async (to) => {
    const ask = to > step
      ? t('Go on to version {n} of 3? The settings of this version are cleared. Your creators stay.', { n: to + 1 })
      : t('Go back to version {n} of 3? Its settings start empty again. Your creators stay.', { n: to + 1 })
    if (!window.confirm(ask)) return
    setBusy(true)
    setErr('')
    try {
      setUser(await api('/me/study', { method: 'POST', body: { step: to } }))
    } catch (e) {
      setErr(e.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
    {target && <div className={`studybar-ghost ${target.side}`} style={{ top: target.y, height: box.current?.offsetHeight }} aria-hidden />}
    <aside ref={box} className={`studybar ${dock.side}${drag ? ' dragging' : ''}${snap ? ' snapping' : ''}`} style={style} aria-label={t('Study version')}>
      <button className="study-grip" onPointerDown={start} onPointerMove={move} onPointerUp={end} onPointerCancel={end} onKeyDown={key}
        aria-label={t('Move this panel: arrow keys')} title={t('Drag to move')}>
        <svg width="18" height="6" viewBox="0 0 18 6" aria-hidden>
          {[3, 9, 15].flatMap((x) => [1.5, 4.5].map((y) => <circle key={`${x}${y}`} cx={x} cy={y} r="1.1" fill="currentColor" />))}
        </svg>
      </button>
      <div className="study-now">{t('Version {n} of 3', { n: step + 1 })}</div>
      <ol className="study-steps" aria-hidden>
        {[0, 1, 2].map((i) => <li key={i} className={i === step ? 'now' : i < step ? 'done' : ''}>{i + 1}</li>)}
      </ol>
      <button disabled={busy || step === 2} onClick={() => go(step + 1)}>{t('Next →')}</button>
      <button disabled={busy || step === 0} onClick={() => go(step - 1)}>{t('← Back')}</button>
      {err && <p role="alert">{err}</p>}
    </aside>
    </>
  )
}

const clampY = (y) => Math.min(Math.max(y, 90), innerHeight - 90)

function loadDock() {
  try {
    const d = JSON.parse(localStorage.getItem('st_studybar'))
    if (d && (d.side === 'left' || d.side === 'right')) return { side: d.side, y: clampY(+d.y || innerHeight / 2) }
  } catch { /* first visit */ }
  return { side: 'right', y: innerHeight / 2 }
}
