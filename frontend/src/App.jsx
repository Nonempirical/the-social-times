import Select from './components/Select.jsx'
import { createContext, useContext, useEffect, useState } from 'react'
import { Link, Navigate, NavLink, Route, Routes, useLocation } from 'react-router-dom'
import { api, getCode, setCode } from './api.js'
import { getLang, LANGS, setLang, t } from './i18n.js'
import Login from './pages/Login.jsx'
import Archive from './pages/Archive.jsx'
import Dashboard from './pages/Dashboard.jsx'
import Magazines from './pages/Magazines.jsx'
import MagazineEdit from './pages/MagazineEdit.jsx'
import Account from './pages/Account.jsx'
import Info from './pages/Info.jsx'
import StudyBar from './components/StudyBar.jsx'

const UserCtx = createContext(null)
export const useUser = () => useContext(UserCtx)

// light / dark switch; the choice is kept on this device (index.html applies it before the first paint)
function ThemeToggle() {
  const [dark, setDark] = useState(() => document.documentElement.dataset.theme === 'dark')
  const flip = () => {
    const next = dark ? 'light' : 'dark'
    document.documentElement.dataset.theme = next
    localStorage.setItem('st_theme', next)
    setDark(!dark)
  }
  return (
    <button type="button" className="theme-switch" role="switch" aria-checked={dark} aria-label={t('Dark mode')}
      title={t(dark ? 'Light mode' : 'Dark mode')} onClick={flip}>
      <svg className="ts-sun" viewBox="0 0 24 24" width="14" height="14" aria-hidden fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
        <circle cx="12" cy="12" r="4" /><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
      </svg>
      <svg className="ts-moon" viewBox="0 0 24 24" width="14" height="14" aria-hidden fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z" />
      </svg>
      <span className="ts-knob" aria-hidden />
    </button>
  )
}

export default function App() {
  const [user, setUser] = useState(null)
  const [ready, setReady] = useState(false)
  const [lang, showLang] = useState(getLang())
  const [picked, setPicked] = useState(false) // chosen on the login page: wins over the saved one
  const loc = useLocation()

  useEffect(() => {
    if (!getCode()) return setReady(true)
    api('/me').then(setUser).catch(() => setCode('')).finally(() => setReady(true))
  }, [])

  // The saved language belongs to the participant (it also sets the printed labels).
  useEffect(() => {
    if (!user) return
    if (user.lang && user.lang !== lang && !picked) {
      setLang(user.lang)
      showLang(user.lang)
    } else if (user.lang !== lang) {
      api('/me', { method: 'PUT', body: { lang } }).then(setUser).catch(() => {})
    }
    setPicked(false)
  }, [user?.code])

  const changeLang = (l) => {
    setLang(l)
    showLang(l)
    if (user) api('/me', { method: 'PUT', body: { lang: l } }).then(setUser).catch(() => {})
    else setPicked(true)
  }

  const logout = () => {
    setCode('')
    setUser(null)
  }

  if (!ready) return null
  const authed = !!user
  const guard = (el) => (authed ? el : <Navigate to="/login" state={{ from: loc.pathname }} replace />)

  return (
    <UserCtx.Provider value={{ user, setUser, logout }}>
      <div className="shell">
        <header className="topbar">
          <Link to="/" className="brand" aria-label="The Social Times">
            <span aria-hidden>
              The S
              <svg className="brand-o" viewBox="0 0 64 56" focusable="false">
                <circle className="brand-dot" cx="35" cy="34" r="17" />
                <path d="M46 17C43 7 28 4 18 15C7 27 9 48 23 50C37 52 48 37 47 21C46.6 15 45 12 42.5 10.5C48 15 55 15.5 63 13" />
              </svg>
              cial <i>Times</i>
            </span>
          </Link>
          {authed && (
            <nav className="mainnav" aria-label={t('Main menu')}>
              <NavLink to="/" end>{t('Home')}</NavLink>
              <NavLink to="/magazines">{t('Magazines')}</NavLink>
              <NavLink to="/archive">{t('Archive')}</NavLink>
            </nav>
          )}
          <Select className="lang" aria-label={t('Language')} value={lang} onChange={changeLang} options={Object.entries(LANGS)} />
          <ThemeToggle />
          {authed ? (
            <>
              <Link to="/account" className="profile">
                <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
                  <circle cx="12" cy="12" r="3" /><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z" />
                </svg>
                <span className="profile-label">{t('Settings')}</span>
              </Link>
              <button className="profile logout" onClick={logout}>
                <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9" />
                </svg>
                <span className="profile-label">{t('Log out')}</span>
              </button>
            </>
          ) : (
            <Link to="/contact" className="small">{t('Contact us')}</Link>
          )}
        </header>
        {authed && user.study && <StudyBar user={user} setUser={setUser} />}
        <main className="content">
          <Routes>
            <Route path="/login" element={authed ? <Navigate to="/" replace /> : <Login />} />
            <Route path="/" element={guard(<Dashboard />)} />
            <Route path="/magazines" element={guard(<Magazines />)} />
            <Route path="/magazines/:id" element={guard(<MagazineEdit />)} />
            <Route path="/archive" element={guard(<Archive />)} />
            <Route path="/account" element={guard(<Account />)} />
            <Route path="/about" element={<Info page="about" />} />
            <Route path="/legal" element={<Info page="legal" />} />
            <Route path="/contact" element={<Info page="contact" />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </main>
        <footer className="footer">
          <Link to="/about">{t('About us')}</Link>
          <Link to="/legal">{t('Legal Notice')}</Link>
          <Link to="/contact">{t('Contact')}</Link>
        </footer>
      </div>
    </UserCtx.Provider>
  )
}
