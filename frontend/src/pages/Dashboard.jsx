import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, fmtDate } from '../api.js'
import { IssueViewer } from '../components/Viewer.jsx'
import { useUser } from '../App.jsx'
import { t } from '../i18n.js'

export default function Dashboard() {
  const { user } = useUser()
  const [issues, setIssues] = useState(null)
  const [mags, setMags] = useState([])
  const [reading, setReading] = useState(null) // the issue that is open

  useEffect(() => {
    api('/issues').then(setIssues)
    api('/magazines').then(setMags)
  }, [])

  const latest = issues?.[0]
  const next = mags.map((m) => m.next_issue_at).sort()[0]
  const days = next ? Math.max(0, Math.ceil((new Date(next) - Date.now()) / 86400000)) : null

  return (
    <div className="page">
      <div className="page-head">
        <h1>{user.name ? t('Welcome back, {name}!', { name: user.name }) : t('Welcome back!')}</h1>
        {latest && mags.length > 0 && (
          <Link className="btn" to={mags.length === 1 ? `/magazines/${mags[0].id}` : '/magazines'}>{t('Edit magazine')}</Link>
        )}
      </div>
      <section className="card notice">
        <div>
          <h2>{latest ? t('{title} No. {n} is ready', { title: latest.magazine_title, n: latest.number }) : t('No issue yet')}</h2>
          <p className="muted">
            {latest ? (days === null ? '' : days === 0 ? t('Your next magazine will arrive in less than a day.') : days === 1 ? t('Your next magazine will arrive in 1 day.') : t('Your next magazine will arrive in {n} days.', { n: days }))
              : t('Add the people you want to follow, then press “Print an issue now”.')}
          </p>
        </div>
        {latest ? <button className="btn accent" onClick={() => setReading(latest)}>{t('Read magazine')}</button>
          : <Link className="btn accent" to={mags[0] ? `/magazines/${mags[0].id}` : '/magazines'}>{t('Set up my magazine')}</Link>}
      </section>

      <h2 className="section-title">{t('Recent issues')}</h2>
      {issues && issues.length === 0 && <p className="muted">{t('Your printed issues will appear here.')}</p>}
      <div className="issue-grid">
        {issues?.map((i) => (
          <button key={i.id} className="issue" onClick={() => setReading(i)}>
            <div className="thumb">
              <img src={i.thumb_url} alt={t('{title} issue {n}, first page', { title: i.magazine_title, n: i.number })} loading="lazy" />
            </div>
            <div className="strong">{i.magazine_title}</div>
            <div className="small muted">{t('No. {n}', { n: i.number })} · {fmtDate(i.created_at)}</div>
          </button>
        ))}
      </div>
      {reading && <IssueViewer issue={reading} onClose={() => setReading(null)} />}
    </div>
  )
}
