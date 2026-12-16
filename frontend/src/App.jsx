import Select from './components/Select.jsx'
import { createContext, useContext, useEffect, useState } from 'react'
import { Link, Navigate, NavLink, Route, Routes, useLocation } from 'react-router-dom'
import { api, getCode, setCode } from './api.js'
import { getLang, LANGS, setLang, t } from './i18n.js'
import Login from './pages/Login.jsx'
import Dashboard from './pages/Dashboard.jsx'
import Magazines from './pages/Magazines.jsx'
import MagazineEdit from './pages/MagazineEdit.jsx'
import Account from './pages/Account.jsx'
import Info from './pages/Info.jsx'
import StudyBar from './components/StudyBar.jsx'

const UserCtx = createContext(null)
export const useUser = () => useContext(UserCtx)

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
          <Link to="/" className="brand">The Social Times</Link>
          {authed && (
            <nav className="mainnav" aria-label={t('Main menu')}>
              <NavLink to="/" end>{t('Home')}</NavLink>
              <NavLink to="/magazines">{t('Magazines')}</NavLink>
            </nav>
          )}
          <Select className="lang" aria-label={t('Language')} value={lang} onChange={changeLang} options={Object.entries(LANGS)} />
          {authed ? (
            <>
              <Link to="/account" className="profile">
                <span className="avatar" aria-hidden>{(user.name || user.code).slice(0, 3).toUpperCase()}</span>
                {t('Settings')}
              </Link>
              <button className="profile logout" onClick={logout}>
                <span className="avatar" aria-hidden>⏻</span>
                {t('Log out')}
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
