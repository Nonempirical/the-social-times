import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import Back from '../components/Back.jsx'
import { api, fmtDate, INTERVALS } from '../api.js'
import { t } from '../i18n.js'

export default function Magazines() {
  const [mags, setMags] = useState(null)
  const nav = useNavigate()
  useEffect(() => {
    api('/magazines').then(setMags)
  }, [])

  const create = async () => {
    const m = await api('/magazines', { method: 'POST', body: { title: t('New magazine') } })
    nav(`/magazines/${m.id}`)
  }

  return (
    <div className="page">
      <Back to="/" />
      <div className="page-head">
        <h1>{t('Magazines')}</h1>
        <button className="btn primary" onClick={create}>{t('+ Create magazine')}</button>
      </div>
      <div className="mag-grid">
        {mags?.map((m) => (
          <Link key={m.id} to={`/magazines/${m.id}`} className="card mag-card">
            <h2>{m.title}</h2>
            <dl>
              <dt>{t('Issued')}</dt><dd>{t(INTERVALS[m.interval])}</dd>
              <dt>{t('Last issue')}</dt><dd>{m.last_published ? fmtDate(m.last_published) : t('not yet')}</dd>
            </dl>
            <span className="strong">{t('Edit →')}</span>
          </Link>
        ))}
      </div>
    </div>
  )
}
