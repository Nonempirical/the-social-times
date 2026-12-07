import { useState } from 'react'
import { api, setCode } from '../api.js'
import { useUser } from '../App.jsx'
import { t } from '../i18n.js'

export default function Login() {
  const { setUser } = useUser()
  const [code, setC] = useState('')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)

  const submit = async (e) => {
    e.preventDefault()
    setErr('')
    setBusy(true)
    try {
      const u = await api('/login', { method: 'POST', body: { code } })
      setCode(u.code)
      setUser(u)
    } catch (e) {
      setErr(e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <form className="card login" onSubmit={submit}>
      <h1>{t('Log in to your account')}</h1>
      <p className="muted">{t('Welcome! Please enter the participant code you received from the study team.')}</p>
      <label htmlFor="code">{t('Participant code')}</label>
      <input id="code" value={code} onChange={(e) => setC(e.target.value)} placeholder={t('e.g. P07')} autoFocus
        autoComplete="off" required />
      {err && <p className="error" role="alert">{err}</p>}
      <button className="btn primary wide" disabled={busy}>{busy ? t('Signing in…') : t('Sign in')}</button>
      <p className="muted small">{t('This is a research prototype. No password is needed and no real names are required.')}</p>
    </form>
  )
}
