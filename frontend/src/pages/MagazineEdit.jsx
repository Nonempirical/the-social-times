import { useCallback, useEffect, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { api, fmtDate } from '../api.js'
import Avatar from '../components/Avatar.jsx'
import Back from '../components/Back.jsx'
import CreatorInput from '../components/CreatorInput.jsx'
import FollowingPicker from '../components/FollowingPicker.jsx'
import PagePreview from '../components/PagePreview.jsx'
import SaveBar from '../components/SaveBar.jsx'
import { IssueViewer } from '../components/Viewer.jsx'
import Select from '../components/Select.jsx'
import { CONTENT, IMPORTANCE } from '../filters.js'
import { t, tServer } from '../i18n.js'
import { useUser } from '../App.jsx'

const WEIGHTS = [
  ['creator_rank', 'Who posted it (your order)'],
  ['relevance', 'Matches your description'],
  ['importance', 'Importance filters'],
  ['engagement', 'Likes & comments'],
  ['recency', 'How recent'],
]
const MAX_POSTS = [0, 1, 2, 3, 4] // 0 = no limit
// three levels (User Study II); stored on the server's 1-5 scale as 5, 3 and 1
const LEVELS = [5, 3, 1]
const RANK_LABELS = { 5: 'All posts', 3: 'Average amount', 1: 'Few posts' }
const levelOf = (rank) => (rank >= 4 ? 5 : rank <= 2 ? 1 : 3)
const STATUS = {
  queued: 'waiting to fetch…',
  fetching: 'fetching posts…',
  ready: 'ready',
  error: 'error',
  private: 'private profile',
  not_found: 'not found',
  paused: 'collection paused',
}

export default function MagazineEdit() {
  const { id } = useParams()
  const nav = useNavigate()
  // User Study II: each version shows only its own controls (A prompt, B levels, C checkboxes)
  const study = useUser().user?.study
  const full = !study
  const showPrompt = full || study.version === 'A'
  const showLevels = full || study.version === 'B'
  const showChecks = full || study.version === 'C'
  const [mag, setMag] = useState(null)
  const [form, setForm] = useState(null) // editable copy of title/interval/page_limit/prefs
  const saved = useRef(null)
  const [newSub, setNewSub] = useState('')
  const [toCheck, setToCheck] = useState(() => new Set()) // creators added on this page, not yet confirmed
  const [dragId, setDragId] = useState(null) // creator card being dragged
  const [dropAt, setDropAt] = useState(null) // { id, side: 'before' | 'after' }
  const [newGroup, setNewGroup] = useState(null) // text while the "new group" field is open
  const [err, setErr] = useState('')
  const [msg, setMsg] = useState('')
  const [openSub, setOpenSub] = useState(null)
  const [printing, setPrinting] = useState(false)
  const [lastIssue, setLastIssue] = useState(null)
  const [reading, setReading] = useState(false)
  const [previewKey, setPreviewKey] = useState(0)

  const load = useCallback(async (resetForm = false) => {
    const m = await api(`/magazines/${id}`)
    setMag(m)
    if (resetForm || !saved.current) {
      const f = { title: m.title, interval: m.interval, page_limit: m.page_limit, orientation: m.orientation, prefs: m.prefs }
      saved.current = JSON.stringify(f)
      setForm(f)
    }
    return m
  }, [id])

  useEffect(() => {
    saved.current = null
    load(true).catch((e) => setErr(e.message))
    setPreviewKey((k) => k + 1)
  }, [load, study?.step])

  // poll while creators are being fetched
  useEffect(() => {
    if (!mag) return
    const busy = mag.loading.length > 0 || mag.scoring > 0 || mag.subscriptions.some((s) => ['queued', 'fetching'].includes(s.status))
    if (!busy) return
    const t = setTimeout(async () => {
      try {
        const m = await load()
        if (m.scoring !== mag.scoring || JSON.stringify(m.subscriptions) !== JSON.stringify(mag.subscriptions)) setPreviewKey((k) => k + 1)
      } catch {
        setMag((m) => ({ ...m })) // network hiccup: keep polling
      }
    }, 4000)
    return () => clearTimeout(t)
  }, [mag, load])

  if (!form) return <div className="page">{err || t('Loading…')}</div>

  const dirty = JSON.stringify(form) !== saved.current
  const setPrefs = (patch) => setForm({ ...form, prefs: { ...form.prefs, ...patch } })
  const flash = (t) => {
    setMsg(t)
    setTimeout(() => setMsg(''), 2500)
  }

  const save = async () => {
    setErr('')
    try {
      const m = await api(`/magazines/${id}`, { method: 'PUT', body: form })
      setMag(m)
      const f = { title: m.title, interval: m.interval, page_limit: m.page_limit, orientation: m.orientation, prefs: m.prefs }
      saved.current = JSON.stringify(f)
      setForm(f)
      setPreviewKey((k) => k + 1)
      flash('Saved.')
    } catch (e) {
      setErr(e.message)
    }
  }
  const undo = () => setForm(JSON.parse(saved.current))

  const addSub = async (username) => {
    setErr('')
    try {
      const m = await api(`/magazines/${id}/subscriptions`, { method: 'POST', body: { username } })
      const before = new Set(mag.subscriptions.map((s) => s.username))
      const added = m.subscriptions.find((s) => !before.has(s.username))
      if (added) setToCheck((c) => new Set(c).add(added.username)) // ask "is this the right person?" once loaded
      setMag(m)
      setNewSub('')
    } catch (e) {
      setErr(e.message)
    }
  }
  const confirmed = (s) => setToCheck((c) => {
    const n = new Set(c)
    n.delete(s.username)
    return n
  })
  // runs a request and shows its error message instead of failing silently
  const attempt = async (fn) => {
    setErr('')
    try {
      await fn()
    } catch (e) {
      setErr(e.message)
    }
  }
  // creators sit in five levels (5 always … 1 rarely); the order within a level breaks ties
  const lanesOf = (subs) => Object.fromEntries(LEVELS.map((r) => [r, subs.filter((s) => levelOf(s.rank) === r)]))
  const saveLanes = (lanes) => {
    const subscriptions = LEVELS.flatMap((r) => lanes[r].map((s) => ({ ...s, rank: r })))
    setMag({ ...mag, subscriptions }) // show it at once, then save
    return attempt(async () => {
      setMag(await api(`/magazines/${id}/order`, { method: 'PUT', body: { items: subscriptions.map((s) => ({ id: s.id, rank: s.rank })) } }))
      setPreviewKey((k) => k + 1)
    })
  }
  // ↑ / ↓: within the level, and past its first or last place into the next level
  const move = (sub, up) => {
    const lanes = lanesOf(mag.subscriptions)
    const lv = levelOf(sub.rank)
    const lane = lanes[lv]
    const k = LEVELS.indexOf(lv)
    const i = lane.findIndex((s) => s.id === sub.id)
    if (up && i > 0) [lane[i - 1], lane[i]] = [lane[i], lane[i - 1]]
    else if (!up && i < lane.length - 1) [lane[i + 1], lane[i]] = [lane[i], lane[i + 1]]
    else if (up && k > 0) { lane.splice(i, 1); lanes[LEVELS[k - 1]].push(sub) }
    else if (!up && k < LEVELS.length - 1) { lane.splice(i, 1); lanes[LEVELS[k + 1]].unshift(sub) }
    else return
    saveLanes(lanes)
  }
  // drag and drop: onto a card (before/after it) or onto an empty part of a level
  const moveTo = (dragged, at) => {
    if (dragged === at.id) return
    const sub = mag.subscriptions.find((s) => s.id === dragged)
    const lanes = lanesOf(mag.subscriptions.filter((s) => s.id !== dragged))
    const lane = lanes[at.level]
    const j = at.id === null ? lane.length : lane.findIndex((s) => s.id === at.id) + (at.side === 'after' ? 1 : 0)
    lane.splice(j, 0, sub)
    saveLanes(lanes)
  }
  const updateSub = (sub, body) => attempt(async () => {
    setMag(await api(`/subscriptions/${sub.id}`, { method: 'PUT', body }))
    setPreviewKey((k) => k + 1)
  })
  const removeSub = (sub, ask = true) => {
    if (ask && !window.confirm(t('Remove @{u} from this magazine?', { u: sub.username }))) return
    confirmed(sub)
    return attempt(async () => {
      setMag(await api(`/subscriptions/${sub.id}`, { method: 'DELETE' }))
      setPreviewKey((k) => k + 1)
    })
  }
  const addGroup = (e) => {
    e.preventDefault()
    if (!newGroup.trim()) return
    return attempt(async () => {
      setMag(await api(`/magazines/${id}/groups`, { method: 'POST', body: { name: newGroup.trim() } }))
      setNewGroup(null)
    })
  }
  const renameGroup = (g, name) => attempt(async () => {
    if (name.trim() && name.trim() !== g.name) setMag(await api(`/groups/${g.id}`, { method: 'PUT', body: { name: name.trim() } }))
  })
  const removeGroup = (g) => {
    if (window.confirm(t('Delete the group “{name}”? Its creators stay in your magazine.', { name: g.name })))
      return attempt(async () => setMag(await api(`/groups/${g.id}`, { method: 'DELETE' })))
  }
  const refreshSub = (sub) => attempt(async () => {
    await api(`/subscriptions/${sub.id}/refresh`, { method: 'POST' })
    await load()
  })

  const loading = mag.loading
  const printNow = async () => {
    if (dirty) await save()
    setPrinting(true)
    setErr('')
    try {
      setLastIssue(await api(`/magazines/${id}/issues`, { method: 'POST' }))
      load()
    } catch (e) {
      setErr(e.message)
    } finally {
      setPrinting(false)
    }
  }

  const removeMag = () => {
    if (!window.confirm(t('Delete “{title}” and all its issues?', { title: mag.title }))) return
    return attempt(async () => {
      await api(`/magazines/${id}`, { method: 'DELETE' })
      nav('/magazines')
    })
  }

  const p = form.prefs
  const leave = (e) => {
    if (dirty && !window.confirm(t('Leave without saving your changes?'))) e.preventDefault()
  }
  const toggles = (items, values, onChange) => (
    <div className="checks">
      {items.map(([k, label]) => (
        <label key={k} className="check">
          <input type="checkbox" checked={!!values[k]} onChange={(e) => onChange({ ...values, [k]: e.target.checked })} />
          {t(label)}
        </label>
      ))}
    </div>
  )

  const subs = mag.subscriptions
  const groupName = (s) => mag.groups.find((g) => g.id === s.group_id)?.name
  const drop = (e) => {
    e.preventDefault()
    e.stopPropagation()
    if (dragId !== null && dropAt) moveTo(dragId, dropAt)
    setDragId(null)
    setDropAt(null)
  }
  const creator = (s, i, first, last) => (
    <li key={s.id} className={`sub card-sub${dragId === s.id ? ' dragging' : ''}${dropAt?.id === s.id ? ` drop-${dropAt.side}` : ''}`}
      draggable={showLevels}
      onDragStart={(e) => { e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', String(s.id)); setDragId(s.id) }}
      onDragEnd={() => { setDragId(null); setDropAt(null) }}
      onDragOver={(e) => {
        if (dragId === null) return
        e.preventDefault()
        e.stopPropagation()
        const r = e.currentTarget.getBoundingClientRect()
        setDropAt({ id: s.id, level: levelOf(s.rank), side: e.clientY < r.top + r.height / 2 ? 'before' : 'after' })
      }}
      onDrop={drop}>
      <div className="sub-row">
        {showLevels && <span className="drag-handle" aria-hidden title={t('Drag to another level, or up and down')}>⠿</span>}
        {showLevels && <span className="place" aria-label={t('Priority {n}', { n: i + 1 })}>{i + 1}</span>}
        <div className="sub-who">
          <Avatar src={s.avatar_url} />
          <div>
            <div className="strong">{s.full_name || s.username}{groupName(s) && <span className="chip group-tag">{groupName(s)}</span>}</div>
            <div className="small muted">@{s.username}{s.status === 'ready' && ` · ${t('{n} posts', { n: s.post_count })}`}</div>
          </div>
        </div>
        {s.status !== 'ready' && <span className={`chip ${s.status}`}>{t(STATUS[s.status] || s.status)}</span>}
        {full && <Select className="rank" aria-label={t('Most posts per issue from @{u}', { u: s.username })} value={s.max_posts || 0}
          onChange={(v) => updateSub(s, { max_posts: v })}
          options={MAX_POSTS.map((n) => [n, n ? t(n === 1 ? 'Max: 1 post' : 'Max: {n} posts', { n }) : t('Max: any')])} />}
        {showLevels && <span className="move">
          <button className="btn icon" disabled={levelOf(s.rank) === LEVELS[0] && first} onClick={() => move(s, true)}
            aria-label={t('Move @{u} up', { u: s.username })} title={t('Move up')}>↑</button>
          <button className="btn icon" disabled={levelOf(s.rank) === LEVELS[LEVELS.length - 1] && last} onClick={() => move(s, false)}
            aria-label={t('Move @{u} down', { u: s.username })} title={t('Move down')}>↓</button>
        </span>}
        <button className="btn icon" aria-expanded={openSub === s.id} aria-label={t('Options for @{u}', { u: s.username })} title={t('Options')}
          onClick={() => setOpenSub(openSub === s.id ? null : s.id)}>⋯</button>
      </div>
      {s.error && s.status !== 'ready' && <p className="hint">{tServer(s.error)}</p>}
      {toCheck.has(s.username) && s.status === 'ready' && (
        <div className="check-who" role="group" aria-label={t('Is this the right person?')}>
          {s.preview_url && <img src={s.preview_url} alt={t('Latest post by @{u}', { u: s.username })} />}
          <div>
            <p className="strong">{t('Is this the right person?')}</p>
            <p className="small muted">{t('{name} (@{u}), latest post shown.', { name: s.full_name || s.username, u: s.username })}</p>
            <div className="actions">
              <button className="btn primary" onClick={() => confirmed(s)}>{t('Yes, that’s right')}</button>
              <button className="btn" onClick={() => removeSub(s, false)}>{t('No, remove')}</button>
            </div>
          </div>
        </div>
      )}
      {toCheck.has(s.username) && ['private', 'not_found'].includes(s.status) && (
        <div className="actions">
          <button className="btn" onClick={() => removeSub(s, false)}>{t('Remove')}</button>
        </div>
      )}
      {openSub === s.id && (
        <div className="sub-options">
          {full && mag.groups.length > 0 && (
            <div className="field">
              <label htmlFor={`g-${s.id}`}>{t('Group')}</label>
              <Select id={`g-${s.id}`} value={s.group_id || 0} onChange={(v) => updateSub(s, { group_id: v })}
                options={[[0, t('No group')], ...mag.groups.map((g) => [g.id, g.name])]} />
            </div>
          )}
          {full && <label className="check">
            <input type="checkbox" checked={!!s.content_types}
              onChange={(e) => updateSub(s, e.target.checked ? { content_types: { ...p.content_types } } : { clear_content_types: true })} />
            {t('Use different content types for this creator')}
          </label>}
          {full && s.content_types && toggles(CONTENT, { ...p.content_types, ...s.content_types }, (v) => updateSub(s, { content_types: v }))}
          <div className="actions">
            <button className="btn" onClick={() => refreshSub(s)}>{t('Load new posts')}</button>
            <button className="btn danger" onClick={() => removeSub(s)}>{t('Remove')}</button>
          </div>
        </div>
      )}
    </li>
  )

  return (
    <div className="page">
      <Back to="/magazines" onClick={leave} />
      <div className="page-head">
        <h1>{mag.title}</h1>
        <a className="btn only-small" href="#print">{t('Preview & print ↓')}</a>
      </div>
      {err && <p className="error" role="alert">{err}</p>}

      <div className="split">
        <div className="col">
          <section className="card">
            <h2>{t('Magazine')}</h2>
            <div className="field">
              <label htmlFor="m-title">{t('Title')}</label>
              <input id="m-title" value={form.title} maxLength={60} onChange={(e) => setForm({ ...form, title: e.target.value })} />
            </div>
            <div className="field-row">
              <div className="field">
                <label htmlFor="m-int">{t('Issued')}</label>
                <Select id="m-int" value={form.interval} onChange={(v) => setForm({ ...form, interval: v })}
                  options={[['day', t('Daily')], ['week', t('Weekly')], ['month', t('Monthly')]]} />
              </div>
              <div className="field">
                <label htmlFor="m-pages">{t('Length')}</label>
                <Select id="m-pages" value={form.page_limit} onChange={(v) => setForm({ ...form, page_limit: v })}
                  options={[1, 2, 3, 4, 5, 6].map((n) => [n, t(n === 1 ? '1 page (up to {p} posts)' : '{n} pages (up to {p} posts)', { n, p: n * 6 - 1 })])} />
              </div>
              <div className="field">
                <label htmlFor="m-orient">{t('Page format')}</label>
                <Select id="m-orient" value={form.orientation} onChange={(v) => setForm({ ...form, orientation: v })}
                  options={[['portrait', t('A4 upright')], ['landscape', t('A4 landscape')]]} />
              </div>
            </div>
          </section>

          <section className="card">
            <div className="row-between">
              <h2>{t('Instagram creators')}</h2>
              {full && newGroup === null && <button className="btn" onClick={() => setNewGroup('')}>{t('+ Add new group')}</button>}
            </div>
            {full && newGroup !== null && (
              <form className="inline-form" onSubmit={addGroup}>
                <label htmlFor="new-group" className="sr-only">{t('Group name')}</label>
                <input id="new-group" autoFocus maxLength={40} value={newGroup} placeholder={t('Group name, e.g. Family')}
                  onChange={(e) => setNewGroup(e.target.value)} />
                <button className="btn primary">{t('Add')}</button>
                <button type="button" className="btn" onClick={() => setNewGroup(null)}>{t('Cancel')}</button>
              </form>
            )}
            <CreatorInput magId={id} value={newSub} onChange={setNewSub} onAdd={addSub} known={subs.map((s) => s.username).join(',')} />
            {mag.following_lookup && <FollowingPicker magId={id} onAdded={(m) => { setMag(m); setPreviewKey((k) => k + 1) }} />}
            {full && mag.groups.length > 0 && (
              <div className="groups-bar">
                <span className="small strong">{t('Groups')}</span>
                {mag.groups.map((g) => (
                  <span key={g.id} className="group-head">
                    <input defaultValue={g.name} maxLength={40} aria-label={t('Group name')} onBlur={(e) => renameGroup(g, e.target.value)}
                      onKeyDown={(e) => e.key === 'Enter' && e.target.blur()} />
                    <button className="btn icon" aria-label={`${t('Delete group')} ${g.name}`} title={t('Delete group')} onClick={() => removeGroup(g)}>✕</button>
                  </span>
                ))}
                <span className="hint">{t('Choose a creator’s group under ⋯.')}</span>
              </div>
            )}
            {subs.length > 0 && !showLevels && (
              <ol className="subs">{subs.map((s, i) => creator(s, i, i === 0, i === subs.length - 1))}</ol>
            )}
            {subs.length > 0 && showLevels && (
              <>
                <p className="hint">{t('How often should each person appear? Drag a card to a level, or use ↑ ↓. Within a level, higher cards win ties.')}</p>
                {(() => {
                  const lanes = lanesOf(subs)
                  let n = 0
                  return LEVELS.map((r, k) => (
                    <section key={r} className={`lane${dropAt?.level === r && dropAt.id === null ? ' drop-lane' : ''}`}
                      aria-label={t(RANK_LABELS[r])}
                      onDragOver={(e) => { if (dragId !== null) { e.preventDefault(); setDropAt({ id: null, level: r }) } }}
                      onDrop={drop}>
                      <h3 className="lane-head">
                        <span className="lane-level">{LEVELS.length - k}</span> {t(RANK_LABELS[r])}
                        <span className="small muted"> · {lanes[r].length}</span>
                      </h3>
                      {lanes[r].length > 0
                        ? <ol className="subs priority">{lanes[r].map((s, i) => creator(s, n++, i === 0, i === lanes[r].length - 1))}</ol>
                        : <p className="hint lane-empty">{t('Drag a creator here')}</p>}
                    </section>
                  ))
                })()}
              </>
            )}
          </section>

          {(showPrompt || showChecks) && <section className="card">
            <h2>{t('What to print')}</h2>
            {showChecks && <fieldset>
              <legend>{t('Type of content')}</legend>
              {toggles(CONTENT, p.content_types, (v) => setPrefs({ content_types: v }))}
            </fieldset>}
            {showChecks && <fieldset>
              <legend>{t('Most important to me')}</legend>
              {toggles(IMPORTANCE, p.importance, (v) => setPrefs({ importance: v }))}
            </fieldset>}
            {showPrompt && <div className="field">
              <label htmlFor="m-prompt">{t('In your own words')}</label>
              <p className="hint">{t("Describe what you want to see, and what you don't.")}</p>
              <textarea id="m-prompt" rows={4} value={p.prompt} onChange={(e) => setPrefs({ prompt: e.target.value })}
                placeholder={t('Example: Show me family news like birthdays, new babies and trips. Leave out ads, memes and food photos.')} />
            </div>}
            {full && <details>
              <summary>{t('Advanced: what matters most')}</summary>
              {WEIGHTS.map(([k, label]) => (
                <div key={k} className="weight">
                  <label htmlFor={`w-${k}`}>{t(label)}</label>
                  <input id={`w-${k}`} type="range" min="0" max="2" step="0.1" value={p.weights[k]}
                    onChange={(e) => setPrefs({ weights: { ...p.weights, [k]: +e.target.value } })} />
                  <span>{(+p.weights[k]).toFixed(1)}</span>
                </div>
              ))}
              <p className="hint">{t('0 = ignore, 2 = very important.')}</p>
            </details>}
          </section>}
        </div>

        <aside className="side" id="print">
          <button className="btn accent wide" onClick={printNow} disabled={printing || !mag.subscriptions.length || loading.length > 0 || mag.scoring > 0}>
            {printing ? t('Printing…') : t('Print an issue now')}
          </button>
          {loading.length > 0 && (
            <p className="hint">{t('Still loading posts from {x}. You can print once everyone has loaded.', { x: loading.map((u) => '@' + u).join(', ') })}</p>
          )}
          {!loading.length && mag.scoring > 0 && (
            <p className="hint" role="status">{t('The AI is reading your posts ({n} left). You can print when it is done.', { n: mag.scoring })}</p>
          )}
          {lastIssue && (
            <p className="ok" role="status">{t('No. {n} is ready.', { n: lastIssue.number })} <button className="link" onClick={() => setReading(true)}>{t('Read magazine')}</button></p>
          )}
          <p className="hint">{t('Next automatic issue: {d}', { d: fmtDate(mag.next_issue_at) })}</p>
          <PagePreview magId={id} settings={form} refreshKey={previewKey} explain />
        </aside>
      </div>
      <button className="btn danger delete" onClick={removeMag}>{t('Delete this magazine')}</button>
      {reading && <IssueViewer issue={lastIssue} onClose={() => setReading(false)} />}
      <SaveBar dirty={dirty} msg={msg} onUndo={undo} onSave={save} />
    </div>
  )
}
