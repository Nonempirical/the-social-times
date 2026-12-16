import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import Back from '../components/Back.jsx'
import MagMark from '../components/MagMark.jsx'
import TrashIcon from '../components/TrashIcon.jsx'
import { useConfirm } from '../components/Confirm.jsx'
import { api, fmtDate, INTERVALS } from '../api.js'
import { t } from '../i18n.js'

export default function Magazines() {
  const [mags, setMags] = useState(null)
  const [confirm, dialog] = useConfirm()
  const nav = useNavigate()
  useEffect(() => {
    api('/magazines').then(setMags)
  }, [])

  const create = async () => {
    const m = await api('/magazines', { method: 'POST', body: { title: t('New magazine') } })
    nav(`/magazines/${m.id}`)
  }

  const remove = async (m) => {
    if (!await confirm({ title: t('Delete “{title}”?', { title: m.title }), text: t('The magazine and all its issues are deleted. This can’t be undone.'),
      action: t('Delete magazine') })) return
    await api(`/magazines/${m.id}`, { method: 'DELETE' })
    setMags((ms) => ms.filter((x) => x.id !== m.id))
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
          <div key={m.id} className="mag-wrap">
          <Link to={`/magazines/${m.id}`} className="card mag-card">
            <MagMark id={m.id} />
            <h2>{m.title}</h2>
            <dl>
              <dt>{t('Issued')}</dt><dd>{t(INTERVALS[m.interval])}</dd>
              <dt>{t('Last issue')}</dt><dd>{m.last_published ? fmtDate(m.last_published) : t('not yet')}</dd>
            </dl>
            <span className="strong">{t('Edit →')}</span>
          </Link>
          <button className="mag-delete" onClick={() => remove(m)}
            aria-label={t('Delete “{title}” and all its issues?', { title: m.title }).replace(/\?$/, '')} title={t('Delete this magazine')}>
            <TrashIcon />
          </button>
          </div>
        ))}
      </div>
      {dialog}
    </div>
  )
}
