import { useState } from 'react'
import { api } from '../api.js'
import { t } from '../i18n.js'

// User Study II moderator control, docked at the right edge and styled apart from the product.
// Shows the step only (no version names, so participants aren't primed). Moving on clears the
// preferences (prompt, levels, checkboxes) but keeps the creators.
export default function StudyBar({ user, setUser }) {
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const { step } = user.study
  const go = async (to) => {
    const ask = to > step
      ? t('Go on to version {n} of 3? The settings of this version are cleared. Your creators stay.', { n: to + 1 })
      : to === 0 && step > 1
        ? t('Start again at version 1 of 3? The settings are cleared. Your creators stay.')
        : t('Go back to version {n} of 3? Its settings start empty again. Your creators stay.', { n: to + 1 })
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
    <aside className="studybar" aria-label={t('Study version')}>
      <div className="study-now">{t('Version {n} of 3', { n: step + 1 })}</div>
      <ol className="study-steps" aria-hidden>
        {[0, 1, 2].map((i) => <li key={i} className={i === step ? 'now' : i < step ? 'done' : ''}>{i + 1}</li>)}
      </ol>
      <button disabled={busy || step === 2} onClick={() => go(step + 1)}>{t('Next →')}</button>
      <button disabled={busy || step === 0} onClick={() => go(step - 1)}>{t('← Back')}</button>
      <button disabled={busy || step === 0} onClick={() => go(0)}>{t('Restart')}</button>
      {err && <p role="alert">{err}</p>}
    </aside>
  )
}
