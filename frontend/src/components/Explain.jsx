import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import Why from './Why.jsx'
import { t } from '../i18n.js'

const POP = 320

// Invisible buttons over the posts of the live preview. Hover, focus or tap shows why the post is there.
export function PostSpots({ doc, rects, page, scale, pageHeight }) {
  const [open, setOpen] = useState(null) // { i, box }
  const timer = useRef()
  const touch = useRef(false)
  const pop = useRef(null)
  const show = (i, el) => {
    clearTimeout(timer.current)
    const page = el.parentElement.getBoundingClientRect() // beside the page, so no post is covered
    setOpen({ i, top: el.getBoundingClientRect().top, left: page.left, right: page.right })
  }
  const hide = () => {
    timer.current = setTimeout(() => setOpen(null), 150)
  }

  useEffect(() => {
    if (!open) return
    const close = () => setOpen(null)
    const key = (e) => e.key === 'Escape' && close()
    const outside = (e) => !e.target.closest?.('.why-pop, .spot') && close()
    window.addEventListener('scroll', close, { passive: true })
    window.addEventListener('keydown', key)
    window.addEventListener('pointerdown', outside)
    return () => {
      window.removeEventListener('scroll', close)
      window.removeEventListener('keydown', key)
      window.removeEventListener('pointerdown', outside)
    }
  }, [open])

  // keep the pop-out on screen; beside the post when there is room, otherwise a sheet at the bottom
  useEffect(() => {
    const el = pop.current
    if (!el || window.innerWidth <= 960) return
    el.style.top = Math.max(8, Math.min(open.top, window.innerHeight - el.offsetHeight - 8)) + 'px'
  }, [open])

  const post = open && doc.posts[open.i]
  const side = open && (open.left > POP + 16 ? { left: open.left - POP - 8 } : { left: open.right + 8 })
  return (
    <>
      {rects.map((r, i) => doc.posts[i] && Math.floor(r.y / pageHeight) === page && (
        <button key={i} className="spot" aria-label={t('Why is this post by {x} here?', { x: doc.posts[i].full_name })} aria-expanded={open?.i === i}
          style={{ left: r.x * scale, top: (r.y - page * pageHeight) * scale, width: r.w * scale, height: r.h * scale }}
          onPointerEnter={(e) => e.pointerType === 'mouse' && show(i, e.currentTarget)}
          onPointerLeave={(e) => e.pointerType === 'mouse' && hide()}
          onFocus={(e) => e.currentTarget.matches(':focus-visible') && show(i, e.currentTarget)} onBlur={hide}
          onPointerDown={(e) => { touch.current = e.pointerType === 'touch' }}
          onClick={(e) => (touch.current && e.detail ? show(i, e.currentTarget) : setOpen(null))} />
      ))}
      {post && createPortal(
        <div className="why-pop" ref={pop} role="status" style={{ ...side, width: POP }}
          onPointerEnter={() => clearTimeout(timer.current)} onPointerLeave={(e) => e.pointerType === 'mouse' && hide()}>
          <Why post={post} doc={doc} />
        </div>, document.body)}
    </>
  )
}

// Posts that didn't make it, in a drawer.
export function LeftOut({ doc }) {
  const ref = useRef(null)
  if (!doc.left_out.length) return null
  return (
    <>
      <button className="btn" onClick={() => ref.current.showModal()}>{t('Not included ({n})', { n: doc.left_out.length })}</button>
      <dialog className="drawer" ref={ref} aria-label={t('Posts that are not included')} onClick={(e) => e.target === ref.current && ref.current.close()}>
        <div className="drawer-body">
          <div className="row-between">
            <h2>{t('Posts that are not included')}</h2>
            <button className="btn icon" aria-label={t('Close')} onClick={() => ref.current.close()}>✕</button>
          </div>
          <ul>
            {doc.left_out.map((p) => (
              <li key={p.shortcode}>
                <div className="left-out">
                  {p.image_file ? <img src={`/media/${p.image_file}`} alt={p.description || ''} loading="lazy" /> : <div className="noimg">Aa</div>}
                  <div className="caption">{p.caption || <em className="muted">{t('(no caption)')}</em>}</div>
                </div>
                <Why post={p} doc={doc} />
              </li>
            ))}
          </ul>
        </div>
      </dialog>
    </>
  )
}
