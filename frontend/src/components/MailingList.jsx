import { useEffect, useState } from 'react'
import { api } from '../api.js'
import { t } from '../i18n.js'
import TrashIcon from './TrashIcon.jsx'

const STATUS = {
  pending: 'Waiting for confirmation',
  active: 'Receives issues',
  unsubscribed: 'Unsubscribed',
}

// A magazine's mailing list: people who get each issue as a PDF by email, once they have confirmed.
// mag: the magazine (auto_mail, mail counts); onMag: called with the magazine after a change
export default function MailingList({ mag, onMag }) {
  const [list, setList] = useState(null)
  const [email, setEmail] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [note, setNote] = useState('')
  const [auto, setAuto] = useState(!!mag.auto_mail) // ticks at once; undone if saving fails
  useEffect(() => setAuto(!!mag.auto_mail), [mag.auto_mail])

  const refresh = async () => {
    setList(await api(`/magazines/${mag.id}/recipients`))
    onMag(await api(`/magazines/${mag.id}`))
  }
  useEffect(() => {
    api(`/magazines/${mag.id}/recipients`).then(setList).catch((e) => setErr(e.message))
  }, [mag.id])

  const run = async (fn) => {
    setErr('')
    setNote('')
    try {
      await fn()
    } catch (e) {
      setErr(e.message)
    }
  }
  const add = (e) => {
    e.preventDefault()
    if (!email.trim()) return
    setBusy(true)
    run(async () => {
      const r = await api(`/magazines/${mag.id}/recipients`, { method: 'POST', body: { email: email.trim() } })
      setEmail('')
      setNote(t('Invitation sent to {x}.', { x: r.email }))
      await refresh()
    }).finally(() => setBusy(false))
  }
  const invite = (r) => run(async () => {
    await api(`/magazines/${mag.id}/recipients/${r.id}/invite`, { method: 'POST' })
    setNote(t('Invitation sent to {x}.', { x: r.email }))
    await refresh()
  })
  const remove = (r) => run(async () => {
    await api(`/magazines/${mag.id}/recipients/${r.id}`, { method: 'DELETE' })
    await refresh()
  })
  const switchAuto = (on) => {
    setAuto(on)
    run(async () => {
      try {
        onMag(await api(`/magazines/${mag.id}`, { method: 'PUT', body: { auto_mail: on } }))
      } catch (e) {
        setAuto(!on)
        throw e
      }
    })
  }

  return (
    <section className="card mailing">
      <h2>{t('Mailing list')}</h2>
      <p className="hint">{t('Send this magazine as a PDF to family and friends. Each person confirms by email before they receive anything, and can unsubscribe at any time.')}</p>
      <form className="mail-add" onSubmit={add}>
        <label htmlFor="mail-new" className="sr-only">{t('Email address')}</label>
        <input id="mail-new" type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder={t('name@example.com')}
          autoComplete="off" maxLength={254} />
        <button className="btn" disabled={busy || !email.trim()}>{busy ? t('Sending…') : t('Invite')}</button>
      </form>
      {err && <p className="error" role="alert">{err}</p>}
      {note && <p className="ok" role="status">{note}</p>}
      {list && list.length > 0 && (
        <ul className="mail-list">
          {list.map((r) => (
            <li key={r.id} className="mail-row">
              <div className="mail-who">
                <div className="mail-email">{r.email}</div>
                <div className={`small mail-status ${r.status}`}>
                  {t(STATUS[r.status] || r.status)}
                  {r.status === 'pending' && r.can_invite && (
                    <> · <button className="link-btn" onClick={() => invite(r)}>{t('Send the invitation again')}</button></>
                  )}
                </div>
              </div>
              <button className="btn icon tip" onClick={() => remove(r)} data-tip={t('Remove')}
                aria-label={t('Remove {x} from the mailing list', { x: r.email })}>
                <TrashIcon />
              </button>
            </li>
          ))}
        </ul>
      )}
      <label className="check">
        <input type="checkbox" checked={auto} onChange={(e) => switchAuto(e.target.checked)} />
        {t('Email each new issue to the list automatically')}
      </label>
      {auto && mag.mail && mag.mail.active === 0 && (
        <p className="hint">{t('Nothing is sent until someone has confirmed.')}</p>
      )}
    </section>
  )
}
