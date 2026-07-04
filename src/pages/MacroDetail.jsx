import React from 'react'
import { Link, useParams, useNavigate } from 'react-router-dom'
import { ArrowLeft, ChevronRight } from 'lucide-react'
import { getMacroTheme, getMacroNews, searchProjects } from '../services/api.js'
import { useData } from '../DataContext.jsx'
import { Card, KPI, NewsList } from '../components/ui.jsx'
import { KV } from './CompanyDetail.jsx'
import { f, dir } from '../lib.jsx'

// Macro theme detail: stats + top registry projects semantically related to the
// theme (RAG over the projects store) + the theme's last-24h news feed.
export default function MacroDetail() {
  const { theme } = useParams()
  const nav = useNavigate()
  const { macro } = useData()
  const fromCtx = macro.find((m) => m.theme === theme)
  const [stats, setStats] = React.useState(fromCtx || null)
  const [news, setNews] = React.useState(null)
  const [projects, setProjects] = React.useState(null)

  React.useEffect(() => {
    if (!fromCtx) getMacroTheme(theme).then(setStats).catch(() => setStats({}))
    else setStats(fromCtx)
    getMacroNews(theme, 200).then(setNews).catch(() => setNews([]))
    // Use the theme name as the semantic query against the project vector store.
    searchProjects(theme, 12).then(setProjects).catch(() => setProjects([]))
  }, [theme]) // eslint-disable-line

  const s = stats || {}

  return (
    <div className="page">
      <div className="breadcrumb"><Link to="/macro"><ArrowLeft size={13} style={{ verticalAlign: '-2px' }} /> Macro Themes</Link> / {theme}</div>
      <div className="detail-hero">
        <div>
          <div className="big">{theme}</div>
          <div className="muted">Climate / policy narrative — live coverage & sentiment</div>
        </div>
      </div>

      <div className="grid kpis" style={{ marginBottom: 16 }}>
        <KPI k="24h Articles" v={s.article_count ?? '—'} s={`${s.articles_last_hour ?? 0} in last hour`} />
        <KPI k="Unique Sources" v={s.source_count ?? '—'} s="24h diversity" />
        <KPI k="Sentiment" v={<span className={dir(s.rolling_sentiment)}>{f(s.rolling_sentiment, 3)}</span>} s="rolling mean" />
        <KPI k="Velocity" v={f(s.velocity, 2)} s={`confidence ${f(s.confidence, 2)}`} tone="up" />
      </div>

      <div className="detail-cols" style={{ marginBottom: 20 }}>
        <div className="detail-left">
          <h3 style={{ margin: '0 0 6px', fontSize: 15 }}>Live Signals <span className="muted" style={{ fontWeight: 400, fontSize: 12 }}>— computed by Pathway</span></h3>
          <KV rows={[
            ['Theme', s.theme || theme],
            ['Sentiment (rolling)', s.rolling_sentiment != null ? <span className={dir(s.rolling_sentiment)}>{f(s.rolling_sentiment, 3)}</span> : null],
            ['Media Velocity', s.velocity != null ? f(s.velocity, 3) : null],
            ['Confidence', s.confidence != null ? f(s.confidence, 3) : null],
            ['Articles — last hour', s.articles_last_hour],
            ['Articles — last 24h', s.article_count ?? s.articles_last_24h],
            ['Unique sources (24h)', s.source_count],
            ['Latest headline', s.headline_sample],
          ]} />
        </div>
        <div className="detail-right">
          <h3 style={{ margin: '0 0 6px', fontSize: 15 }}>News — last 24h {news ? `(${news.length})` : ''}</h3>
          <div className="card" style={{ maxHeight: '72vh', overflowY: 'auto' }}>
            {news == null ? <div className="empty">loading…</div>
              : news.length === 0 ? <div className="empty">No news tagged to “{theme}” in the last 24h.</div>
              : <NewsList items={news} />}
          </div>
        </div>
      </div>

      <div>
        <h3 style={{ margin: '0 0 6px', fontSize: 15 }}>Related Carbon Projects <span className="muted" style={{ fontWeight: 400, fontSize: 12 }}>— semantic match (RAG)</span></h3>
        <Card>
          {projects == null ? <div className="empty">searching project store…</div>
            : projects.length === 0 ? <div className="empty">No related projects found.</div>
            : (
              <div className="tbl-wrap">
                <table>
                  <thead><tr><th className="l">Project</th><th className="l">Category</th><th>Spot $/t</th><th></th></tr></thead>
                  <tbody>
                    {projects.map((p) => {
                      const traded = p.best_price > 0
                      return (
                        <tr key={p.project_id} className="clik" onClick={() => nav(`/project/${p.project_id}`)}>
                          <td className="l" style={{ maxWidth: 240, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                            <span className="sym" style={{ fontSize: 12, color: 'var(--muted)' }}>{p.project_id}</span>&nbsp; {p.project_name || p.name}
                          </td>
                          <td className="l"><span className="badge violet">{p.category}</span></td>
                          <td className={traded ? 'up' : 'muted'}>{traded ? '$' + f(p.best_price, 2) : '—'}</td>
                          <td><ChevronRight size={15} className="chev" /></td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            )}
        </Card>
      </div>
    </div>
  )
}
