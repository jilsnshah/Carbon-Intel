import React from 'react'
import {
  getAnalytics, getEnrichedNews, getCompanyRisk, getMacroTrends, getHighImpact, getProjects,
  connectSocket, onUpdate, CHANNEL,
} from './services/api.js'

// ── helpers ────────────────────────────────────────────────────────────────
const f = (v, d = 2) => (v == null || isNaN(v) ? '—' : Number(v).toFixed(d))
const pct = (v) => (v == null || isNaN(v) ? '—' : `${Number(v) >= 0 ? '+' : ''}${Number(v).toFixed(2)}`)
const dir = (v) => (v == null ? 'flat' : v > 0 ? 'up' : v < 0 ? 'down' : 'flat')
const sc = (s) => (s == null ? 'neu' : s > 0.05 ? 'pos' : s < -0.05 ? 'neg' : 'neu')
const sl = (s) => (s == null ? 'NEU' : s > 0.05 ? 'POS' : s < -0.05 ? 'NEG' : 'NEU')
const riskCls = (r) => (r == null ? 'flat' : r >= 0.4 ? 'risk-hi' : r >= 0.2 ? 'risk-md' : 'risk-lo')

function Panel({ title, count, children }) {
  return (
    <section className="panel">
      <div className="hdr">{title}<span className="c">{count != null ? count : ''}</span></div>
      <div className="content">{children}</div>
    </section>
  )
}
const Empty = ({ w }) => <div className="empty">awaiting {w}…</div>

// ── ticker tape ──────────────────────────────────────────────────────────────
function Tape({ companies }) {
  if (!companies.length) return <div className="tape"><div className="track" /></div>
  const items = companies.filter((c) => c.ticker)
  const one = items.map((c) => (
    <span className="t" key={c.ticker}>
      <span className="sym">{c.ticker}</span>{' '}
      <span>{f(c.stock_price, 2)}</span>{' '}
      <span className={dir(c.change_percent)}>{pct(c.change_percent)}%</span>
    </span>
  ))
  return (
    <div className="tape">
      <div className="track">{one}{one}</div>
    </div>
  )
}

// ── tables ───────────────────────────────────────────────────────────────────
function CompanyTable({ items }) {
  if (!items.length) return <Empty w="company risk" />
  const rows = [...items].sort((a, b) => (b.risk_score || 0) - (a.risk_score || 0))
  return (
    <table>
      <thead><tr>
        <th className="l">TKR</th><th>LAST</th><th>CHG%</th><th>RISK</th><th>VEL</th><th>CONF</th><th>24H</th><th>SENT</th>
      </tr></thead>
      <tbody>{rows.map((c) => (
        <tr key={c.ticker}>
          <td className="l sym">{c.ticker}</td>
          <td>{f(c.stock_price, 2)}</td>
          <td className={dir(c.change_percent)}>{pct(c.change_percent)}</td>
          <td className={riskCls(c.risk_score)}>{f(c.risk_score, 3)}</td>
          <td>{f(c.velocity, 2)}</td>
          <td>{f(c.confidence, 2)}</td>
          <td>{c.articles_last_24h ?? c.article_count ?? '—'}</td>
          <td className={dir(c.rolling_sentiment)}>{f(c.rolling_sentiment, 2)}</td>
        </tr>
      ))}</tbody>
    </table>
  )
}

function MacroTable({ items }) {
  if (!items.length) return <Empty w="macro trends" />
  const rows = [...items].sort((a, b) => (b.article_count || 0) - (a.article_count || 0))
  return (
    <table>
      <thead><tr>
        <th className="l">THEME</th><th>24H</th><th>VEL</th><th>CONF</th><th>SRC</th><th>SENT</th>
      </tr></thead>
      <tbody>{rows.map((m) => (
        <tr key={m.theme}>
          <td className="l sym" style={{ color: 'var(--violet)' }}>{m.theme}</td>
          <td>{m.articles_last_24h ?? m.article_count}</td>
          <td>{f(m.velocity, 2)}</td>
          <td>{f(m.confidence, 2)}</td>
          <td>{m.source_count ?? '—'}</td>
          <td className={dir(m.rolling_sentiment)}>{f(m.rolling_sentiment, 2)}</td>
        </tr>
      ))}</tbody>
    </table>
  )
}

function HighImpactTable({ items }) {
  if (!items.length) return <Empty w="high-impact events" />
  return (
    <table>
      <thead><tr>
        <th className="l">TYPE</th><th className="l">ENTITY</th><th>RISK</th><th>VEL</th><th>CONF</th><th>SENT</th>
      </tr></thead>
      <tbody>{items.map((e, i) => (
        <tr key={e.event_id || `${e.event_type}-${e.ticker}-${e.theme}-${i}`}>
          <td className="l"><span className={`badge ${e.event_type === 'MACRO_SURGE' ? 'macro' : ''}`}>{e.event_type === 'HIGH_IMPACT' ? 'RISK' : 'SURGE'}</span></td>
          <td className="l sym">{e.event_type === 'HIGH_IMPACT' ? e.ticker : e.theme}</td>
          <td className={riskCls(e.risk_score)}>{e.event_type === 'HIGH_IMPACT' ? f(e.risk_score, 3) : '—'}</td>
          <td>{f(e.velocity, 2)}</td>
          <td>{f(e.confidence, 2)}</td>
          <td className={dir(e.rolling_sentiment)}>{f(e.rolling_sentiment, 2)}</td>
        </tr>
      ))}</tbody>
    </table>
  )
}

function ProjectsTable({ items }) {
  if (!items.length) return <Empty w="projects" />
  const rows = [...items].sort((a, b) => (b.price || 0) - (a.price || 0)).slice(0, 80)
  return (
    <table>
      <thead><tr>
        <th className="l">PROJECT</th><th className="l">COUNTRY</th><th>PRICE</th>
      </tr></thead>
      <tbody>{rows.map((p) => (
        <tr key={p.project_id || p.id}>
          <td className="l" style={{ maxWidth: 220, overflow: 'hidden', textOverflow: 'ellipsis' }}>{p.project_name || p.name}</td>
          <td className="l" style={{ color: 'var(--muted)' }}>{p.country}</td>
          <td className="up">{f(p.price, 2)}</td>
        </tr>
      ))}</tbody>
    </table>
  )
}

function News({ items }) {
  if (!items.length) return <Empty w="live news" />
  return (
    <div className="news">{items.map((n) => (
      <div className="n" key={n.news_id || n.title}>
        <div className="h">{n.link ? <a href={n.link} target="_blank" rel="noreferrer">{n.title}</a> : n.title}</div>
        <div className="m">
          <span>{n.source}</span>
          <span className={`tag ${n.classification === 'company' ? 'company' : 'macro'}`}>{n.classification === 'company' ? (n.ticker || 'CO') : (n.theme || 'MACRO')}</span>
          <span className={`tag ${sc(n.sentiment_score)}`}>{sl(n.sentiment_score)}</span>
        </div>
      </div>
    ))}</div>
  )
}

// ── app ───────────────────────────────────────────────────────────────────────
export default function App() {
  const [live, setLive] = React.useState(false)
  const [clock, setClock] = React.useState(new Date())
  const [analytics, setAnalytics] = React.useState(null)
  const [news, setNews] = React.useState([])
  const [companies, setCompanies] = React.useState([])
  const [macro, setMacro] = React.useState([])
  const [highImpact, setHighImpact] = React.useState([])
  const [projects, setProjects] = React.useState([])

  React.useEffect(() => {
    getAnalytics().then(setAnalytics).catch(() => {})
    getEnrichedNews(50).then(setNews).catch(() => {})
    getCompanyRisk(60).then(setCompanies).catch(() => {})
    getMacroTrends(30).then(setMacro).catch(() => {})
    getHighImpact(20).then(setHighImpact).catch(() => {})
    getProjects(200).then(setProjects).catch(() => {})

    connectSocket(setLive)
    onUpdate(CHANNEL.news, (rows) => setNews(rows))
    onUpdate(CHANNEL.company, (rows) => setCompanies(rows))
    onUpdate(CHANNEL.macro, (rows) => setMacro(rows))
    onUpdate(CHANNEL.highImpact, (rows) => setHighImpact(rows))
    onUpdate(CHANNEL.projects, (rows) => setProjects(rows))

    const t = setInterval(() => setClock(new Date()), 1000)
    return () => clearInterval(t)
  }, [])

  const sent = analytics?.news?.by_sentiment || {}
  const totalNews = analytics?.news?.total ?? news.length
  const ts = clock.toISOString().replace('T', ' ').slice(0, 19) + ' UTC'

  return (
    <div className="term">
      <div className="cmdbar">
        <span className="prompt">CARB&nbsp;&lt;GO&gt;</span>
        <span>CARBON MARKET INTELLIGENCE TERMINAL</span>
        <span className="spacer" />
        <span className="clock">{ts}</span>
      </div>

      <Tape companies={companies} />

      <div className="wrap">
        <div className="stats">
          <div className="stat"><div className="k">Companies</div><div className="v">{analytics?.finance?.total_tickers ?? companies.length}</div><div className="s">tracked · ranked by risk</div></div>
          <div className="stat"><div className="k">Macro Themes</div><div className="v">{macro.length}</div><div className="s">active surfaces</div></div>
          <div className="stat"><div className="k">News Sentiment</div><div className="v" style={{ fontSize: 16 }}><span className="up">{sent.positive ?? 0}▲</span> <span style={{ color: 'var(--muted)' }}>{sent.neutral ?? 0}■</span> <span className="down">{sent.negative ?? 0}▼</span></div><div className="s">{totalNews} recent articles</div></div>
          <div className="stat"><div className="k">Carbon Projects</div><div className="v">{analytics?.projects?.total ?? projects.length}</div><div className="s">Verra registry</div></div>
        </div>

        <div className="grid">
          <Panel title="Company Risk" count={companies.length}><CompanyTable items={companies} /></Panel>
          <Panel title="Live News" count={news.length}><News items={news} /></Panel>
          <Panel title="Macro Trends" count={macro.length}><MacroTable items={macro} /></Panel>
          <Panel title="High-Impact Events" count={highImpact.length}><HighImpactTable items={highImpact} /></Panel>
          <Panel title="Carbon Projects" count={projects.length}><ProjectsTable items={projects} /></Panel>
        </div>
      </div>

      <div className="fnbar">
        <span className="f"><b>F1</b> NEWS</span>
        <span className="f"><b>F2</b> RISK</span>
        <span className="f"><b>F3</b> MACRO</span>
        <span className="f"><b>F4</b> EVENTS</span>
        <span className="f"><b>F5</b> PROJECTS</span>
        <span className="spacer" />
        <span className={`live ${live ? '' : 'off'}`}>{live ? '● LIVE — streaming' : '● OFFLINE'}</span>
      </div>
    </div>
  )
}
