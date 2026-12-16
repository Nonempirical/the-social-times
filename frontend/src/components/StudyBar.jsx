import { useState } from 'react'
import { api } from '../api.js'
import { t } from '../i18n.js'

const NAMES = { A: 'Prompt', B: 'Ranking', C: 'Checkboxes' }

// User Study II: which version the participant is on, in their order, and the switch to the next one.
// Moving on clears the preferences (prompt, levels, checkboxes) but keeps the creators.
export default function StudyBar({ user, setUser }) {
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const { order, step } = user.study
  const go = async (to) => {
    const ask = to > step
      ? t('Go on to version {n} of 3 ({name})? The settings of this version are cleared. Your creators stay.', { n: to + 1, name: t(NAMES[order[to]]) })
      : t('Go back to version {n} of 3 ({name})? Its settings start empty again. Your creators stay.', { n: to + 1, name: t(NAMES[order[to]]) })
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
    <div className="studybar" role="region" aria-label={t('Study version')}>
      <span className="strong">{t('Version {n} of 3', { n: step + 1 })}: {t(NAMES[order[step]])}</span>
      <ol className="study-steps" aria-label={t('Order of the versions')}>
        {order.map((v, i) => (
          <li key={v} className={i === step ? 'now' : i < step ? 'done' : ''} aria-current={i === step ? 'step' : undefined}>
            {v} · {t(NAMES[v])}
          </li>
        ))}
      </ol>
      <span className="study-actions">
        {step > 0 && <button className="btn" disabled={busy} onClick={() => go(step - 1)}>{t('← Previous')}</button>}
        {step < 2
          ? <button className="btn primary" disabled={busy} onClick={() => go(step + 1)}>{t('Next version →')}</button>
          : <span className="small muted">{t('Last version')}</span>}
      </span>
      {err && <p className="error" role="alert">{err}</p>}
    </div>
  )
}
