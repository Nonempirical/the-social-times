import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api, fmtDate } from '../api.js'
import { IssueViewer } from '../components/Viewer.jsx'
import { magColor, magInk } from '../components/MagMark.jsx'
import Select from '../components/Select.jsx'
import { IMPORTANCE } from '../filters.js'
import { locale, t } from '../i18n.js'

// Short tag names: the "Most important to me" labels without their examples in brackets.
const TAG = Object.fromEntries(IMPORTANCE.map(([k, label]) => [k, label]))
const tagName = (k) => (TAG[k] ? t(TAG[k]).replace(/\s*\(.*\)$/, '') : k)
const month = (iso) => iso.slice(0, 7) // "2026-11"
const monthName = (m) => new Date(`${m}-15T12:00:00`).toLocaleDateString(locale(), { month: 'long', year: 'numeric' })

// Every printed issue as spines on shelves, one shelf per month, newest first.
// Search (creators and captions) runs on the server; tag, magazine and month filters run here.
// The filters live in the address (?q=&tag=&mag=&from=&to=), so a reload or coming back keeps them.
export default function Archive() {
  const [params, setParams] = useSearchParams()
  const text = params.get('q') || ''
  const tags = (params.get('tag') || '').split(',').filter(Boolean)
  const mag = params.get('mag') || ''
  const from = params.get('from') || ''
  const to = params.get('to') || ''
  const [typed, setTyped] = useState(text)
  const [all, setAll] = useState(null) // every issue, for the magazine and month choices
  const [found, setFound] = useState(null) // the issues that match the search text
  const [error, setError] = useState('')
  const [reading, setReading] = useState(null)
  const shelves = useRef(null)

  const set = (changes) => setParams((prev) => {
    const next = new URLSearchParams(prev)
    for (const [k, v] of Object.entries(changes)) v ? next.set(k, v) : next.delete(k)
    return next
  }, { replace: true })

  useEffect(() => {
    api('/archive').then(setAll).catch((e) => setError(e.message))
  }, [])
  // the search box writes to the address after a short pause; the address drives the search
  useEffect(() => {
    if (typed.trim() === text) return
    const id = setTimeout(() => set({ q: typed.trim() }), 250)
    return () => clearTimeout(id)
  }, [typed])
  useEffect(() => {
    if (!text) return setFound(null)
    let live = true
    api(`/archive?q=${encodeURIComponent(text)}`).then((r) => live && setFound(r)).catch((e) => live && setError(e.message))
    return () => { live = false }
  }, [text])

  const base = text ? found : all
  const shown = useMemo(() => (base || []).filter((i) =>
    (!mag || String(i.magazine_id) === mag)
    && (!from || month(i.created_at) >= from)
    && (!to || month(i.created_at) <= to)
    && tags.every((k) => i.tags.some((x) => x.key === k))), [base, mag, from, to, tags.join()])

  // choices come from every issue, so a filter never hides its own options
  const mags = useMemo(() => {
    const seen = new Map()
    for (const i of all || []) if (!seen.has(i.magazine_id)) seen.set(i.magazine_id, i.magazine_title)
    return [...seen]
  }, [all])
  const months = useMemo(() => [...new Set((all || []).map((i) => month(i.created_at)))].sort().reverse(), [all])
  const tagCounts = useMemo(() => {
    const n = {}
    for (const i of shown) for (const x of i.tags) n[x.key] = (n[x.key] || 0) + 1
    return n
  }, [shown])
  const groups = useMemo(() => {
    const g = []
    for (const i of shown) {
      const m = month(i.created_at)
      if (g.at(-1)?.month !== m) g.push({ month: m, issues: [] })
      g.at(-1).issues.push(i)
    }
    return g
  }, [shown])

  const filtered = !!(text || tags.length || mag || from || to)
  const clear = () => {
    setTyped('')
    setParams(new URLSearchParams(), { replace: true })
  }
  const toggleTag = (k) => set({ tag: (tags.includes(k) ? tags.filter((x) => x !== k) : [...tags, k]).join(',') })
  // arrow keys move along the shelves
  const move = (e) => {
    if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return
    const spines = [...shelves.current.querySelectorAll('.spine')]
    const at = spines.indexOf(document.activeElement)
    const next = spines[at + (e.key === 'ArrowRight' ? 1 : -1)]
    if (next) {
      e.preventDefault()
      next.focus()
    }
  }

  return (
    <div className="page archive">
      <div className="page-head">
        <h1>{t('Archive')}</h1>
        {all && <p className="muted small archive-count">
          {filtered ? t('{n} of {m} issues', { n: shown.length, m: all.length }) : t('{n} issues', { n: all.length })}
        </p>}
      </div>

      <div className="archive-filters" role="search">
        <input type="search" value={typed} onChange={(e) => setTyped(e.target.value)}
          placeholder={t('Search creators or captions')} aria-label={t('Search creators or captions')} />
        <Select aria-label={t('Magazine')} value={mag} onChange={(v) => set({ mag: v })}
          options={[['', t('All magazines')], ...mags.map(([id, title]) => [String(id), title])]} />
        <Select aria-label={t('From')} value={from} onChange={(v) => set({ from: v })}
          options={[['', t('From the first issue')], ...[...months].reverse().map((m) => [m, monthName(m)])]} />
        <Select aria-label={t('To')} value={to} onChange={(v) => set({ to: v })}
          options={[['', t('To the latest issue')], ...months.map((m) => [m, monthName(m)])]} />
        {filtered && <button className="btn" onClick={clear}>{t('Clear')}</button>}
      </div>
      <div className="archive-tags" role="group" aria-label={t('Topics')}>
        {IMPORTANCE.map(([k]) => (tagCounts[k] || tags.includes(k)) && (
          <button key={k} className={`tag-chip${tags.includes(k) ? ' on' : ''}`} aria-pressed={tags.includes(k)} onClick={() => toggleTag(k)}>
            {tagName(k)} <span className="tag-n">{tagCounts[k] || 0}</span>
          </button>
        ))}
      </div>

      {error && <p className="error" role="alert">{error}</p>}
      {all && all.length === 0 && (
        <p className="muted archive-empty">{t('Your printed issues will appear here.')} <Link to="/magazines">{t('Go to your magazines')}</Link></p>
      )}
      {all && all.length > 0 && base && shown.length === 0 && (
        <p className="muted archive-empty">{t('No issue matches.')} <button className="link-btn" onClick={clear}>{t('Clear the filters')}</button></p>
      )}

      <div className="shelves" ref={shelves} onKeyDown={move}>
        {groups.map((g) => (
          <section key={g.month} className="shelf" aria-label={monthName(g.month)}>
            <h2 className="shelf-label">{monthName(g.month)}</h2>
            <div className="shelf-row">
              {g.issues.map((i) => {
                const name = `${i.magazine_title} ${t('No. {n}', { n: i.number })}`
                return (
                  <button key={i.id} className="spine" onClick={() => setReading(i)}
                    aria-label={`${name}, ${fmtDate(i.created_at)}`}
                    style={{ '--spine': magColor(i.magazine_id), '--spine-ink': magInk(i.magazine_id),
                      '--spine-h': `${Math.min(15, 13 + (i.n_posts || 0) * 0.1)}rem` }}>
                    <span className="spine-no">{i.number}</span>
                    <span className="spine-title">{i.magazine_title}</span>
                    <span className="spine-date">{new Date(i.created_at).toLocaleDateString(locale(), { day: 'numeric', month: 'short' })}</span>
                    <span className="spine-card" aria-hidden>
                      <img src={i.thumb_url} alt="" loading="lazy" />
                      <span className="strong">{name}</span>
                      <span className="small muted">{fmtDate(i.created_at)}</span>
                      {i.tags.length > 0 && <span className="small">{i.tags.slice(0, 3).map((x) => tagName(x.key)).join(' · ')}</span>}
                    </span>
                  </button>
                )
              })}
            </div>
          </section>
        ))}
      </div>
      {reading && <IssueViewer issue={reading} onClose={() => setReading(null)} />}
    </div>
  )
}
