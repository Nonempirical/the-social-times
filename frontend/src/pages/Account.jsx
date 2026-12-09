import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api.js'
import { useUser } from '../App.jsx'
import Back from '../components/Back.jsx'
import Select from '../components/Select.jsx'
import PagePreview from '../components/PagePreview.jsx'
import SaveBar from '../components/SaveBar.jsx'
import { getLang, t } from '../i18n.js'

const FONTS = ['Garamond', 'Times New Roman', 'Arial', 'Roboto', 'Atkinson Hyperlegible']

export default function Account() {
  const { user, setUser, logout } = useUser()
  const [name, setName] = useState(user.name)
  const [email, setEmail] = useState(user.email)
  const [size, setSize] = useState(user.text_size)
  const [font, setFont] = useState(user.font)
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')
  const [magId, setMagId] = useState(null)
  const [clearing, setClearing] = useState(false)
  const nav = useNavigate()
  useEffect(() => {
    api('/magazines').then((m) => setMagId(m[0]?.id))
  }, [])

  const save = async (fields) => {
    const u = await api('/me', { method: 'PUT', body: fields })
    setUser(u)
    setMsg('Saved.')
    setTimeout(() => setMsg(''), 2000)
  }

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

  const dirty = name !== user.name || email !== user.email || size !== user.text_size || font !== user.font
  const undo = () => {
    setName(user.name)
    setEmail(user.email)
    setSize(user.text_size)
    setFont(user.font)
  }

  return (
    <div className="page">
      <Back to="/" />
      <div className="page-head"><h1>{t('Settings')}</h1></div>
      <div className="split">
        <div className="col">
          <section className="card">
            <h2>{t('Printed magazine')}</h2>
            <p className="hint">{t('These only change your printed magazine, not this website.')}</p>
            <div className="field">
              <label htmlFor="acc-size">{t('Text size: {n}%', { n: size })}</label>
              <div className="slider-row">
                <span aria-hidden>A</span>
                <input id="acc-size" type="range" min="80" max="160" step="10" value={size}
                  onChange={(e) => setSize(+e.target.value)} />
                <span aria-hidden className="big-a">A</span>
              </div>
            </div>
            <div className="field">
              <label htmlFor="acc-font">{t('Typography')}</label>
              <Select id="acc-font" value={font} onChange={setFont} options={FONTS.map((f) => [f, f])} />
            </div>
          </section>
          <section className="card">
            <h2>{t('Profile')}</h2>
            <div className="field">
              <label htmlFor="acc-name">{t('Name')}</label>
              <input id="acc-name" value={name} onChange={(e) => setName(e.target.value)} placeholder={t('Shown on your magazine')} />
            </div>
            <div className="field">
              <label htmlFor="acc-email">{t('Email (optional)')}</label>
              <input id="acc-email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} />
            </div>
            <div className="row-between">
              <span className="muted">{t('Logged in as {code}', { code: user.code })}</span>
              <button className="btn" onClick={logout}>{t('Log out')}</button>
            </div>
          </section>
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
        <aside className="side">{magId && <PagePreview magId={magId} settings={{ text_size: size, font }} />}</aside>
      </div>
      <SaveBar dirty={dirty} msg={msg} onUndo={undo} onSave={() => save({ name, email, text_size: size, font })} />
    </div>
  )
}
