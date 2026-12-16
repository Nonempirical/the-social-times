import { useEffect, useId, useState } from 'react'
import { api } from '../api.js'
import { t } from '../i18n.js'

// "Add a creator" field. Focusing it opens the study's creator list; typing filters it and also suggests
// creators other participants already follow (free: nothing is fetched from Instagram).
// Picking one, or pressing Add, calls onAdd(username). `known` (usernames already added) refreshes the list.
// "National Geographic" -> NG, "smittenkitchen" -> SM
const initials = (name) => {
  const words = name.replace(/[@._-]+/g, ' ').trim().split(/\s+/)
  return (words.length > 1 ? words[0][0] + words[1][0] : words[0].slice(0, 2)).toUpperCase()
}

export default function CreatorInput({ magId, value, onChange, onAdd, known = '' }) {
  const [hits, setHits] = useState([])
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(-1)
  const listId = useId()

  useEffect(() => {
    const term = value.trim()
    if (!open || term.includes('/')) {
      if (term.includes('/')) setHits([])
      return
    }
    let alive = true
    const timer = setTimeout(() => {
      api(`/magazines/${magId}/suggestions?q=${encodeURIComponent(term)}`)
        .then((h) => {
          if (!alive) return
          setHits(h)
          setActive(-1)
        })
        .catch(() => {})
    }, term ? 200 : 0)
    return () => {
      alive = false
      clearTimeout(timer)
    }
  }, [magId, value, open, known])

  const shown = open && hits.length > 0
  const pick = (h) => {
    setOpen(false)
    onAdd(h.username)
  }
  const keys = (e) => {
    if (!shown) {
      if (e.key === 'ArrowDown') setOpen(true)
      return
    }
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault()
      const n = hits.length
      setActive((a) => (e.key === 'ArrowDown' ? (a + 1) % n : (a - 1 + n) % n))
    } else if (e.key === 'Enter' && active >= 0) {
      e.preventDefault()
      pick(hits[active])
    } else if (e.key === 'Escape') {
      setOpen(false)
    }
  }

  return (
    <form className="field" onSubmit={(e) => { e.preventDefault(); if (value.trim()) { setOpen(false); onAdd(value) } }}>
      <label htmlFor="new-sub">{t('Add a creator (public profiles only)')}</label>
      <div className="inline-form suggest-wrap">
        <input id="new-sub" value={value} placeholder={t('@username or profile link')} autoCapitalize="none" autoCorrect="off"
          autoComplete="off" role="combobox" aria-expanded={shown} aria-controls={listId} aria-autocomplete="list"
          aria-activedescendant={shown && active >= 0 ? `${listId}-${active}` : undefined}
          onChange={(e) => { onChange(e.target.value); setOpen(true) }} onKeyDown={keys}
          onFocus={() => setOpen(true)} onClick={() => setOpen(true)} onBlur={() => setTimeout(() => setOpen(false), 150)} />
        <button className="btn primary">{t('Add')}</button>
        {shown && (
          <ul className="suggest" id={listId} role="listbox" aria-label={t('Suggestions')}>
            {hits.map((h, i) => (
              <li key={h.username} id={`${listId}-${i}`} role="option" aria-selected={i === active}
                className={i === active ? 'active' : ''} onMouseDown={(e) => { e.preventDefault(); pick(h) }}>
                {h.avatar_url || h.preview_url
                  ? <img className="suggest-pic" src={h.avatar_url || h.preview_url} alt="" />
                  : <span className="suggest-pic suggest-ini" aria-hidden>{initials(h.full_name || h.username)}</span>}
                <span>
                  <span className="strong">{h.full_name || h.username}</span>
                  <span className="small muted"> @{h.username}</span>
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
      <p className="hint">{t('Tip: in the Instagram app, open the profile, tap ⋯ and “Copy profile URL”, then paste it here.')}</p>
    </form>
  )
}
