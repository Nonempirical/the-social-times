import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { api, getCode } from '../api.js'
import { t, tServer } from '../i18n.js'
import { useConfirm } from './Confirm.jsx'

// A4 in CSS pixels (96 per inch), upright or on its side
export const pageSize = (doc) => (doc?.landscape ? [1122.5, 793.7] : [793.7, 1122.5])
const MAX_ZOOM = 5 // times "fit page"
const clampZoom = (z) => Math.min(MAX_ZOOM, Math.max(1, z))

async function download(url, title, body) {
  const res = await fetch(url, {
    method: body ? 'POST' : 'GET',
    headers: { 'Content-Type': 'application/json', 'X-Participant': getCode() },
    body: body && JSON.stringify(body),
  })
  if (!res.ok) {
    const d = await res.json().catch(() => ({}))
    throw new Error(tServer(typeof d.detail === 'string' ? d.detail : 'Something went wrong'))
  }
  const a = document.createElement('a')
  a.href = URL.createObjectURL(await res.blob())
  a.download = `${title}.pdf`
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 10000)
}

// Full-screen magazine: flick through the pages, zoom, download, close.
// "Fit page" is measured in CSS pixels, so browser zoom alone would shrink the page back to the same size
// while the bars grow. Zoom gestures and keys inside the viewer therefore zoom the page instead.
// doc = { html, pages }; pdf = { url, body? }
// extra: more buttons for the bar; message: a short confirmation under it
export default function Viewer({ title, doc, pdf, startPage = 0, error, onClose, extra, message }) {
  const dialog = useRef(null)
  const stage = useRef(null)
  const touch = useRef(null)
  const [page, setPage] = useState(startPage)
  const [size, setSize] = useState({ w: 0, h: 0 })
  const [zoom, setZoom] = useState(1) // times "fit page"
  const anchor = useRef(null) // keeps the point under the pointer in place while zooming
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const pages = doc?.pages || 1
  const [W, H] = pageSize(doc)
  const closeRef = useRef(onClose)
  closeRef.current = onClose

  // The viewer gets its own entry in the browser history, so Back (button, trackpad swipe, Alt+←,
  // Backspace) closes the viewer instead of leaving the page underneath. The router's own state is
  // kept in the entry, so the URL and the router stay where they are.
  useEffect(() => {
    if (!window.history.state?.viewer) window.history.pushState({ ...window.history.state, viewer: true }, '')
    const onPop = () => closeRef.current()
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])
  // Closing from inside the viewer steps back over its history entry; the popstate above then closes it.
  const close = () => {
    if (window.history.state?.viewer) window.history.back()
    else onClose()
  }

  useEffect(() => {
    const d = dialog.current
    d.showModal()
    const ro = new ResizeObserver(([e]) => setSize({ w: e.contentRect.width, h: e.contentRect.height }))
    ro.observe(stage.current)

    // Ctrl/Cmd + scroll and trackpad pinch (a wheel event with ctrlKey) zoom the page, not the website.
    const onWheel = (e) => {
      if (!e.ctrlKey && !e.metaKey) return
      e.preventDefault()
      zoomBy(Math.exp(-e.deltaY * (e.deltaMode === 1 ? 0.05 : 0.0025)), e.clientX, e.clientY)
    }
    // The same for Ctrl/Cmd + plus, minus and 0.
    const onKey = (e) => {
      if (!e.ctrlKey && !e.metaKey) return
      if (e.key === '+' || e.key === '=') zoomBy(1.25)
      else if (e.key === '-') zoomBy(1 / 1.25)
      else if (e.key === '0') setZoom(1)
      else return
      e.preventDefault()
    }
    d.addEventListener('wheel', onWheel, { passive: false })
    d.addEventListener('keydown', onKey)

    // Browser zoom from the menu still gets through: grow the page with it instead of against it.
    let dpr = window.devicePixelRatio
    let mq
    const onDpr = () => {
      const now = window.devicePixelRatio
      setZoom((z) => clampZoom(z * (now / dpr)))
      dpr = now
      watch()
    }
    const watch = () => {
      mq?.removeEventListener('change', onDpr)
      mq = window.matchMedia(`(resolution: ${dpr}dppx)`)
      mq.addEventListener('change', onDpr)
    }
    watch()
    return () => {
      ro.disconnect()
      d.removeEventListener('wheel', onWheel)
      d.removeEventListener('keydown', onKey)
      mq.removeEventListener('change', onDpr)
      d.close()
    }
  }, [])

  // Zoom around a point on screen (default: the middle of the stage).
  function zoomBy(factor, x, y) {
    const st = stage.current
    if (!st) return
    const r = st.getBoundingClientRect()
    const px = (x ?? r.left + r.width / 2) - r.left
    const py = (y ?? r.top + r.height / 2) - r.top
    setZoom((z) => {
      const next = clampZoom(z * factor)
      if (next !== z) anchor.current = { px, py, sx: st.scrollLeft, sy: st.scrollTop, ratio: next / z }
      return next
    })
  }
  useLayoutEffect(() => {
    const a = anchor.current
    const st = stage.current
    if (!a || !st) return
    anchor.current = null
    st.scrollLeft = (a.sx + a.px) * a.ratio - a.px
    st.scrollTop = (a.sy + a.py) * a.ratio - a.py
  }, [zoom])

  const go = (n) => {
    setPage((p) => Math.max(0, Math.min(pages - 1, p + n)))
    stage.current.scrollTo(0, 0)
  }
  const fit = Math.min(size.w / W, size.h / H)
  const scale = fit * zoom

  const save = async () => {
    setBusy(true)
    setErr('')
    try {
      await download(pdf.url, title, pdf.body)
    } catch (e) {
      setErr(e.message)
    } finally {
      setBusy(false)
    }
  }
  const swipe = (e) => {
    const s = touch.current
    touch.current = null
    if (!s || zoom > 1 || (window.visualViewport?.scale || 1) > 1.05) return
    const dx = e.changedTouches[0].clientX - s.x
    const dy = e.changedTouches[0].clientY - s.y
    if (Math.abs(dx) > 50 && Math.abs(dx) > 1.5 * Math.abs(dy)) go(dx < 0 ? 1 : -1)
  }

  return (
    <dialog className="viewer" ref={dialog} aria-label={title}
      onCancel={(e) => { e.preventDefault(); close() }}
      onKeyDown={(e) => {
        if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
          e.preventDefault()
          go(e.key === 'ArrowRight' ? 1 : -1)
        } else if (e.key === 'Backspace' && !e.ctrlKey && !e.metaKey && !e.altKey) {
          e.preventDefault()
          close()
        }
      }}>
      <div className="viewer-bar">
        <button className="back" onClick={close}><span aria-hidden>←</span> {t('Back')}</button>
        <span className="strong viewer-title">{title}</span>
        <div className="viewer-zoom" role="group" aria-label={t('Zoom')}>
          <button className="btn icon" onClick={() => zoomBy(1 / 1.25)} disabled={!doc || zoom <= 1} aria-label={t('Zoom out')} title={t('Zoom out')}>−</button>
          <button className="btn" onClick={() => setZoom(1)} disabled={!doc || zoom === 1} title={t('Fit page')}>
            {zoom === 1 ? t('Fit page') : `${Math.round(zoom * 100)} %`}
          </button>
          <button className="btn icon" onClick={() => zoomBy(1.25)} disabled={!doc || zoom >= MAX_ZOOM} aria-label={t('Zoom in')} title={t('Zoom in')}>+</button>
        </div>
        {extra}
        <button className="btn accent" onClick={save} disabled={busy || !doc}>{busy ? t('Downloading…') : t('Download PDF')}</button>
        <button className="btn icon viewer-close" onClick={close} aria-label={t('Close')} title={t('Close')}>✕</button>
      </div>
      {(err || error) && <p className="error" role="alert">{err || error}</p>}
      {message && !err && !error && <p className="ok viewer-message" role="status">{message}</p>}
      <div className="viewer-stage" ref={stage}
        onTouchStart={(e) => { touch.current = e.touches.length === 1 ? { x: e.touches[0].clientX, y: e.touches[0].clientY } : null }}
        onTouchEnd={swipe}>
        {!doc && !error && <p>{t('Loading…')}</p>}
        {doc && size.w > 0 && (
          <div className="viewer-page" style={{ width: W * scale, height: H * scale }}>
            <iframe title={title} tabIndex={-1} sandbox="allow-scripts" scrolling="no" srcDoc={doc.html}
              style={{ width: W, height: H * pages, transform: `translateY(${-page * H * scale}px) scale(${scale})` }} />
          </div>
        )}
      </div>
      <div className="viewer-nav">
        <button className="btn" onClick={() => go(-1)} disabled={!page} aria-label={t('Previous page')}>←</button>
        <span aria-live="polite">{t('Page {a} / {b}', { a: page + 1, b: pages })}</span>
        <button className="btn" onClick={() => go(1)} disabled={page >= pages - 1} aria-label={t('Next page')}>→</button>
      </div>
    </dialog>
  )
}

// A magazine that has already been printed. With a confirmed mailing list it can be emailed from here.
export function IssueViewer({ issue, onClose }) {
  const [doc, setDoc] = useState(null)
  const [error, setError] = useState('')
  const [sending, setSending] = useState(false)
  const [message, setMessage] = useState('')
  const [mailed, setMailed] = useState(issue.mailed || 0)
  const [confirm, dialog] = useConfirm()
  useEffect(() => {
    api(`/issues/${issue.id}/page`).then(setDoc).catch((e) => setError(e.message))
  }, [issue.id])

  const mail = async () => {
    const again = mailed > 0
    if (again && !await confirm({
      title: t('Send this issue again?'),
      text: mailed >= issue.mail_active ? t('Everyone on the list already has it. They would get it once more.')
        : t('{n} of {m} people on the list already have it. They would get it once more.', { n: mailed, m: issue.mail_active }),
      action: t('Send again'), tone: 'accent',
    })) return
    setSending(true)
    setError('')
    setMessage('')
    try {
      const r = await api(`/issues/${issue.id}/mail`, { method: 'POST', body: { again } })
      setMailed((n) => Math.max(n, r.sent))
      setMessage(r.failed ? t('Sent to {n}, failed for {f}. Try again later.', { n: r.sent, f: r.failed })
        : r.sent === 0 ? t('Everyone on the list already has this issue.')
        : r.sent === 1 ? t('Sent to 1 person.') : t('Sent to {n} people.', { n: r.sent }))
    } catch (e) {
      setError(e.message)
    } finally {
      setSending(false)
    }
  }

  const name = `${issue.magazine_title} ${t('No. {n}', { n: issue.number })}`
  return <Viewer title={name} doc={doc} error={error} message={message} pdf={{ url: issue.pdf_url }} onClose={onClose}
    extra={issue.mail_active > 0 && <>
      <button className="btn" onClick={mail} disabled={sending || !doc}>{sending ? t('Sending…') : t('Email to my list')}</button>
      {dialog}
    </>} />
}
