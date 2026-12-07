import { fmtDate } from '../api.js'
import Avatar from './Avatar.jsx'
import { IMPORTANCE } from '../filters.js'
import { t, tServer } from '../i18n.js'

// Same names and order as the sliders under "Advanced: what matters most".
const FACTORS = [
  ['creator_rank', 'Who posted it (your ranks)'],
  ['relevance', 'Matches your description'],
  ['importance', 'Importance filters'],
  ['engagement', 'Likes & comments'],
  ['recency', 'How recent'],
]

// Why one post is, or isn't, in the magazine.
export default function Why({ post: p, doc }) {
  const weights = doc.weights
  // what sets this post apart: the factor that lifts it most above the average candidate
  const all = [...doc.posts, ...doc.left_out]
  const avg = (k) => all.reduce((s, x) => s + x.components[k], 0) / all.length
  const top = FACTORS.map(([k, l]) => [weights[k] * (p.components[k] - avg(k)), l]).sort((a, b) => b[0] - a[0])[0]
  // each further post by the same creator counts a little less
  const crowded = p.score > Math.min(...doc.posts.map((x) => x.final))
  return (
    <div className="why">
      <div className="small"><Avatar username={p.username} /><span className="strong">{p.full_name}</span> · {fmtDate(p.taken_at)}</div>
      <p className="strong">
        {p.excluded ? t('Left out: {x}', { x: tServer(p.excluded) })
          : p.selected ? t('Stands out for: {x}', { x: t(top[1]) })
            : t(crowded ? 'Left out: enough other posts by {x}' : 'Left out: other posts scored higher', { x: p.full_name })}
      </p>
      <dl>
        {FACTORS.map(([k, l]) => {
          const n = Math.round(p.components[k] * 100)
          const off = !weights[k]
          return (
            <div key={k} className={off ? 'off' : ''}>
              <dt>{t(l)}</dt>
              <dd>{off ? t('not counted') : `${n}%`}</dd>
              <i><b style={{ width: off ? 0 : `${n}%` }} /></i>
              {k === 'relevance' && p.reason && <dd className="reason">{tServer(p.reason)}{p.relevance_source === 'heuristic' && ` (${t('by keywords, not AI')})`}</dd>}
              {k === 'importance' && p.matched.length > 0 && (
                <dd className="reason">{IMPORTANCE.filter(([x]) => p.matched.includes(x)).map(([, l]) => t(l)).join(', ')}</dd>
              )}
            </div>
          )
        })}
      </dl>
      <div className="small muted">{t('Score {n}', { n: Math.round(p.score * 100) })}</div>
    </div>
  )
}
