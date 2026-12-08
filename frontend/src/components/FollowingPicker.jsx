import { useState } from 'react'
import { api } from '../api.js'
import { t } from '../i18n.js'

// Optional: load the accounts a participant's *public* Instagram profile follows and tick the ones to add.
// The list only lives in this component; the server doesn't store it, and it is dropped once creators are added.
export default function FollowingPicker({ magId, onAdded }) {
  const [open, setOpen] = useState(false)
  const [username, setUsername] = useState('')
  const [accounts, setAccounts] = useState(null)
  const [picked, setPicked] = useState({})
  const [filter, setFilter] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  const close = () => {
    setOpen(false)
    setAccounts(null)
    setPicked({})
    setFilter('')
    setErr('')
  }

  const load = async (e) => {
    e.preventDefault()
    if (!username.trim()) return
    setErr('')
    setBusy(true)
    try {
      const r = await api(`/magazines/${magId}/following`, { method: 'POST', body: { username } })
      setAccounts(r.accounts)
      setPicked({})
    } catch (e) {
      setErr(e.message)
    } finally {
      setBusy(false)
    }
  }

  const add = async () => {
    const usernames = Object.keys(picked).filter((u) => picked[u])
    if (!usernames.length) return
    setBusy(true)
    setErr('')
    try {
      onAdded(await api(`/magazines/${magId}/subscriptions/bulk`, { method: 'POST', body: { usernames } }))
      close()
    } catch (e) {
      setErr(e.message)
    } finally {
      setBusy(false)
    }
  }

  if (!open)
    return (
      <p>
        <button type="button" className="btn" onClick={() => setOpen(true)}>{t('Pick from the accounts you follow')}</button>
      </p>
    )

  const open_ = (accounts || []).filter((a) => !a.is_private)
  const privateCount = (accounts || []).length - open_.length
  const f = filter.trim().toLowerCase().replace(/^@/, '')
  const shown = open_.filter((a) => !f || a.username.includes(f) || a.full_name.toLowerCase().includes(f))
  const count = Object.values(picked).filter(Boolean).length

  return (
    <div className="picker">
      <div className="row-between">
        <h3>{t('Pick from the accounts you follow')}</h3>
        <button type="button" className="btn icon" aria-label={t('Close')} title={t('Close')} onClick={close}>✕</button>
      </div>
      {!accounts && (
        <form className="field" onSubmit={load}>
          <p className="hint">
            {t('If your Instagram profile is public, we can load the accounts you follow so you can choose from them. You never log in to Instagram here. We only keep the accounts you add.')}
          </p>
          <label htmlFor="own-ig">{t('Your Instagram username')}</label>
          <div className="inline-form">
            <input id="own-ig" value={username} onChange={(e) => setUsername(e.target.value)} placeholder={t('@username or profile link')}
              autoCapitalize="none" autoCorrect="off" disabled={busy} />
            <button className="btn primary" disabled={busy}>{busy ? t('Loading…') : t('Load')}</button>
          </div>
          {busy && <p className="hint" role="status">{t('This can take up to a minute.')}</p>}
        </form>
      )}
      {err && <p className="error" role="alert">{err}</p>}
      {accounts && (
        <>
          <p className="hint">
            {t('You follow {n} public accounts.', { n: open_.length })}
            {privateCount > 0 && ' ' + t('{n} private accounts can’t be included.', { n: privateCount })}
          </p>
          {open_.length > 8 && (
            <input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder={t('Search by name')}
              aria-label={t('Search by name')} autoCapitalize="none" autoCorrect="off" />
          )}
          <ul className="picker-list">
            {shown.map((a) => (
              <li key={a.username}>
                <label className="check">
                  <input type="checkbox" disabled={a.added} checked={a.added || !!picked[a.username]}
                    onChange={(e) => setPicked({ ...picked, [a.username]: e.target.checked })} />
                  <span>
                    {a.full_name || '@' + a.username}
                    <span className="small muted"> @{a.username}{a.added && ` · ${t('already added')}`}</span>
                  </span>
                </label>
              </li>
            ))}
          </ul>
          <div className="inline-form">
            <button type="button" className="btn primary" disabled={busy || !count} onClick={add}>
              {count === 1 ? t('Add 1 creator') : t('Add {n} creators', { n: count })}
            </button>
            <button type="button" className="btn" onClick={close}>{t('Cancel')}</button>
          </div>
        </>
      )}
    </div>
  )
}
