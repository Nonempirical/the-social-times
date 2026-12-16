import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api.js'
import { useUser } from '../App.jsx'
import Back from '../components/Back.jsx'
import { getLang, t } from '../i18n.js'

export default function Account() {
  const { user, setUser, logout } = useUser()
  const [err, setErr] = useState('')
  const [clearing, setClearing] = useState(false)
  const nav = useNavigate()

  const clear = async () => {
    if (!window.confirm(t('Delete everything in {code} and start a new test?', { code: user.code }))) return
    setClearing(true)
    try {
      await api('/me/reset', { method: 'POST' })
      setUser(await api('/me', { method: 'PUT', body: { lang: getLang() } })) // keep the language printed issues use
      nav('/')
    } finally {
      setClearing(false)
    }
  }

  const deleteAll = async () => {
    if (!window.confirm(t('Delete all your data, including every printed issue?'))) return
    setErr('')
    try {
      await api('/me', { method: 'DELETE' })
      logout()
    } catch (e) {
      setErr(e.message)
    }
  }

  return (
    <div className="page">
      <Back to="/" />
      <div className="page-head"><h1>{t('Settings')}</h1></div>
      <div className="split">
        <div className="col">
          {user.test && (
            <section className="card">
              <h2>{t('Test account')}</h2>
              <p className="hint">{t('This account is for testing. It starts empty every time someone logs in with {code}, and you can clear it here to run the next test.', { code: user.code })}</p>
              <button className="btn danger" onClick={clear} disabled={clearing}>{t('Clear test account')}</button>
            </section>
          )}
          <section className="card">
            <h2>{t('Your data')}</h2>
            <p className="hint">{t('Deletes your settings, your magazines and every printed issue. This cannot be undone.')}</p>
            {err && <p className="error" role="alert">{err}</p>}
            <button className="btn danger" onClick={deleteAll}>{t('Delete my data')}</button>
          </section>
        </div>
      </div>
    </div>
  )
}
