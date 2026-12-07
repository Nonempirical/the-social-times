import { Link } from 'react-router-dom'
import { t } from '../i18n.js'

export default function Back({ to, onClick }) {
  return <Link to={to} className="back" onClick={onClick}><span aria-hidden>←</span> {t('Back')}</Link>
}
