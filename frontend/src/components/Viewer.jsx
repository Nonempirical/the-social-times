import { useEffect, useRef, useState } from 'react'
import { api, getCode } from '../api.js'
import { t, tServer } from '../i18n.js'

const W = 793.7 // A4 in CSS pixels (96 per inch)
const H = 1122.5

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
// doc = { html, pages }; pdf = { url, body? }
export default function Viewer({ title, doc, pdf, startPage = 0, error, onClose }) {
  const dialog = useRef(null)
  const stage = useRef(null)
  const touch = useRef(null)
  const [page, setPage] = useState(startPage)
  const [size, setSize] = useState({ w: 0, h: 0 })
  const [zoom, setZoom] = useState(false)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const pages = doc?.pages || 1

  useEffect(() => {
    const d = dialog.current
    d.showModal()
    const ro = new ResizeObserver(([e]) => setSize({ w: e.contentRect.width, h: e.contentRect.height }))
    ro.observe(stage.current)
    return () => {
      ro.disconnect()
      d.close()
    }
  }, [])

  const go = (n) => {
    setPage((p) => Math.max(0, Math.min(pages - 1, p + n)))
    stage.current.scrollTo(0, 0)
  }
  const fit = Math.min(size.w / W, size.h / H)
  const scale = zoom ? Math.max(1.25, fit * 1.5) : fit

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
    if (!s || zoom || (window.visualViewport?.scale || 1) > 1.05) return
    const dx = e.changedTouches[0].clientX - s.x
    const dy = e.changedTouches[0].clientY - s.y
    if (Math.abs(dx) > 50 && Math.abs(dx) > 1.5 * Math.abs(dy)) go(dx < 0 ? 1 : -1)
  }

  return (
    <dialog className="viewer" ref={dialog} aria-label={title}
      onCancel={(e) => { e.preventDefault(); onClose() }}
      onKeyDown={(e) => {
        if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
          e.preventDefault()
          go(e.key === 'ArrowRight' ? 1 : -1)
        }
      }}>
      <div className="viewer-bar">
        <span className="strong viewer-title">{title}</span>
        <button className="btn" onClick={() => setZoom(!zoom)} disabled={!doc}>{zoom ? t('Fit page') : t('Zoom in')}</button>
        <button className="btn accent" onClick={save} disabled={busy || !doc}>{busy ? t('Downloading…') : t('Download PDF')}</button>
        <button className="btn icon" onClick={onClose} aria-label={t('Close')} title={t('Close')}>✕</button>
      </div>
      {(err || error) && <p className="error" role="alert">{err || error}</p>}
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

// A magazine that has already been printed.
export function IssueViewer({ issue, onClose }) {
  const [doc, setDoc] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => {
    api(`/issues/${issue.id}/page`).then(setDoc).catch((e) => setError(e.message))
  }, [issue.id])
  return <Viewer title={`${issue.magazine_title} ${t('No. {n}', { n: issue.number })}`} doc={doc} error={error}
    pdf={{ url: issue.pdf_url }} onClose={onClose} />
}
