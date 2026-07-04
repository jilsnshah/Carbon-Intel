import React from 'react'
import { Search, ChevronRight } from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import { useData } from '../DataContext.jsx'
import { Card, KPI } from '../components/ui.jsx'
import { f, dir } from '../lib.jsx'

// Surfaces the macro_trends table Pathway computes: per-theme 24h coverage,
// unique-source diversity, rolling sentiment, media velocity and confidence.
export default function MacroPage() {
  const { macro } = useData()
  const nav = useNavigate()
  const [q, setQ] = React.useState('')
  const [sort, setSort] = React.useState('article_count')

  const rows = macro
    .filter((m) => !q || (m.theme || '').toLowerCase().includes(q.toLowerCase()))
    .sort((a, b) => (b[sort] || 0) - (a[sort] || 0))

  const totalArticles = macro.reduce((s, m) => s + (m.article_count || 0), 0)
  const hottest = [...macro].sort((a, b) => (b.velocity || 0) - (a.velocity || 0))[0]
  const avgSent = macro.length ? macro.reduce((s, m) => s + (m.rolling_sentiment || 0), 0) / macro.length : 0

  const Th = ({ k, children }) => (
    <th className="sortable" onClick={() => setSort(k)}>{children}{sort === k ? ' ↓' : ''}</th>
  )

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Macro Themes</h1>
          <div className="sub">Climate/policy narratives tracked across the news stream — coverage, velocity, sentiment & confidence</div>
        </div>
      </div>

      <div className="grid kpis" style={{ marginBottom: 16 }}>
        <KPI k="Themes Tracked" v={macro.length} s="live narrative clusters" />
        <KPI k="24h Articles" v={totalArticles} s="Σ across all themes" />
        <KPI k="Hottest Theme" v={hottest?.theme || '—'} s={hottest ? `velocity ${f(hottest.velocity, 2)}` : ''} tone="up" />
        <KPI k="Avg Sentiment" v={<span className={dir(avgSent)}>{f(avgSent, 3)}</span>} s="mean rolling sentiment" />
      </div>

      <div className="filters">
        <div style={{ position: 'relative', flex: 1, maxWidth: 320 }}>
          <Search size={15} style={{ position: 'absolute', left: 11, top: 10, color: 'var(--muted)' }} />
          <input className="input" style={{ paddingLeft: 32 }} placeholder="Search theme…" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
      </div>

      <Card>
        <div className="tbl-wrap">
          <table>
            <thead><tr>
              <th className="l">Theme</th><Th k="article_count">24h Articles</Th><Th k="articles_last_hour">1h</Th>
              <Th k="source_count">Sources</Th><Th k="rolling_sentiment">Sentiment</Th>
              <Th k="velocity">Velocity</Th><Th k="confidence">Confidence</Th><th className="l">Latest headline</th><th></th>
            </tr></thead>
            <tbody>
              {rows.length === 0 && <tr><td colSpan={9}><div className="empty">no macro themes yet…</div></td></tr>}
              {rows.map((m) => (
                <tr key={m.theme} className="clik" onClick={() => nav(`/macro/${encodeURIComponent(m.theme)}`)}>
                  <td className="l sym">{m.theme}</td>
                  <td>{m.article_count ?? '—'}</td>
                  <td className="muted">{m.articles_last_hour ?? 0}</td>
                  <td>{m.source_count ?? '—'}</td>
                  <td className={dir(m.rolling_sentiment)}>{f(m.rolling_sentiment, 3)}</td>
                  <td>{f(m.velocity, 2)}</td>
                  <td>{f(m.confidence, 2)}</td>
                  <td className="l muted" style={{ maxWidth: 340, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{m.headline_sample || '—'}</td>
                  <td><ChevronRight size={15} className="chev" /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
      <p className="muted" style={{ fontSize: 12.5, marginTop: 10 }}>
        Velocity = 1−2<sup>−r</sup> where r = (24·articles_1h)/articles_24h (surge vs 24h baseline). Confidence blends
        article volume (÷20), source diversity (÷5) and a 0.8 macro entity-agreement factor. All computed live in Pathway.
      </p>
    </div>
  )
}
