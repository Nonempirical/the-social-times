import { useEffect, useRef, useState } from 'react'
import { api } from '../api.js'
import { getLang, t } from '../i18n.js'
import { LeftOut, PostSpots } from './Explain.jsx'
import Viewer from './Viewer.jsx'

const W = 793.7 // A4 in CSS pixels (96 per inch)
const H = 1122.5
const LENS = 260
const CARD_IN = 85.6 / 25.4 // width of a bank card, in inches

// CSS "mm" are not real millimetres on most screens, so people can match a bank card once.
const guessPpi = () => (/Mac/.test(navigator.platform) && window.devicePixelRatio >= 2 ? 127 : 96)

// Live A4 mock-up of the printed magazine. Hovering shows the page at its real printed size,
// or with `explain` why each post was chosen.
export default function PagePreview({ magId, settings, refreshKey, explain }) {
  const [doc, setDoc] = useState(null)
  const [rects, setRects] = useState([]) // where the posts are, reported by the page itself
  const [page, setPage] = useState(0)
  const [width, setWidth] = useState(300)
  const [lens, setLens] = useState(null)
  const [ppi, setPpi] = useState(() => +localStorage.getItem('st_ppi') || guessPpi())
  const [calibrate, setCalibrate] = useState(false)
  const [full, setFull] = useState(false)
  const pointer = useRef('mouse')
  const box = useRef(null)
  const key = JSON.stringify({ ...settings, lang: getLang() })

  useEffect(() => {
    let alive = true
    const t = setTimeout(() => {
      api(`/magazines/${magId}/page`, { method: 'POST', body: JSON.parse(key) })
        .then((d) => alive && setDoc(d))
        .catch(() => {})
    }, 400)
    return () => {
      alive = false
      clearTimeout(t)
    }
  }, [magId, key, refreshKey])

  useEffect(() => {
    if (!box.current) return
    const ro = new ResizeObserver(([e]) => setWidth(e.contentRect.width))
    ro.observe(box.current)
    return () => ro.disconnect()
  }, [])

  useEffect(() => {
    const onMsg = (e) => {
      const f = box.current?.querySelector('iframe')
      if (f && e.source === f.contentWindow && Array.isArray(e.data?.posts)) setRects(e.data.posts)
    }
    window.addEventListener('message', onMsg)
    return () => window.removeEventListener('message', onMsg)
  }, [])

  const pages = doc?.pages || 1
  const cur = Math.min(page, pages - 1)
  const scale = width / W
  const real = ppi / 96
  const move = (e) => {
    const r = box.current.getBoundingClientRect()
    setLens({ x: e.clientX - r.left, y: e.clientY - r.top })
  }
  const frame = (style) => (
    <iframe title="" aria-hidden tabIndex={-1} sandbox="allow-scripts" scrolling="no" srcDoc={doc.html}
      style={{ width: W, height: H * pages, border: 0, transformOrigin: '0 0', ...style }} />
  )

  return (
    <div className="a4">
      <div className="row-between">
        <span className="strong small">{t('Live preview')}</span>
        {pages > 1 && (
          <span className="small">
            <button className="link" onClick={() => setPage(cur - 1)} disabled={!cur} aria-label={t('Previous page')}>←</button>
            {' '}{t('Page {a} / {b}', { a: cur + 1, b: pages })}{' '}
            <button className="link" onClick={() => setPage(cur + 1)} disabled={cur === pages - 1} aria-label={t('Next page')}>→</button>
          </span>
        )}
      </div>
      <div className={`a4-wrap${explain ? '' : ' zoom'}`}
        onPointerDownCapture={(e) => { pointer.current = e.pointerType }}
        // a tap shows the explanation or the magnifier instead
        onClick={(e) => doc && (e.detail === 0 || pointer.current !== 'touch') && setFull(true)}
        {...(!explain && { onPointerMove: move, onPointerDown: move, onPointerLeave: () => setLens(null) })}>
        <div className="a4-page" ref={box} style={{ height: H * scale }}>
          {doc && frame({ transform: `translateY(${-cur * H * scale}px) scale(${scale})` })}
        </div>
        {doc && explain && <PostSpots doc={doc} rects={rects} page={cur} scale={scale} pageHeight={H} />}
        {doc && !explain && (
          <div className="a4-lens" style={{
            width: LENS, height: LENS, left: (lens?.x || 0) - LENS / 2, top: (lens?.y || 0) - LENS / 2,
            visibility: lens ? 'visible' : 'hidden',
          }}>
            {frame({
              transform: `translate(${LENS / 2 - ((lens?.x || 0) / scale) * real}px, ${LENS / 2 - ((lens?.y || 0) / scale + cur * H) * real}px) scale(${real})`,
            })}
          </div>
        )}
      </div>
      {doc && <button className="btn" onClick={() => setFull(true)}>{t('Open full screen')}</button>}
      {full && doc && <Viewer title={`${doc.title} – ${t('Live preview')}`} doc={doc} startPage={cur} onClose={() => setFull(false)}
        pdf={{ url: `/api/magazines/${magId}/page.pdf`, body: JSON.parse(key) }} />}
      {explain && doc && (
        <>
          <p className="hint">{t('Hover over or tap a post to see why it was chosen.')}</p>
          {doc.prompt_pending && <p className="hint">{t('Save to apply your new description.')}</p>}
          <LeftOut doc={doc} />
        </>
      )}
      {!explain && <p className="hint">
        🔍 {t('Hover over or touch the page to see it at printed size.')}{' '}
        <button className="link" onClick={() => setCalibrate(!calibrate)}>{calibrate ? t('Done') : t('Size looks off?')}</button>
      </p>}
      {calibrate && (
        <div>
          <p className="hint">{t('Hold a bank card against the screen and move the slider until the box is as wide as the card.')}</p>
          <div className="a4-card" style={{ width: CARD_IN * ppi }} />
          <input type="range" min="70" max="200" value={ppi} aria-label={t('Match the box to a bank card')} onChange={(e) => {
            setPpi(+e.target.value)
            localStorage.setItem('st_ppi', e.target.value)
          }} />
        </div>
      )}
    </div>
  )
}
