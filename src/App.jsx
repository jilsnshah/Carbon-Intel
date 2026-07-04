import React from 'react'
import {
  getAnalytics, getEnrichedNews, getCompanyRisk, getMacroTrends, getHighImpact, getProjects,
  getNewsImpact, getCarbonIndex, sendChat, connectSocket, onUpdate, CHANNEL,
  getCompanyDetails, getCompanyInsights, getCompanyFutureImpact,
  getProjectDetails, getProjectReport, companyCustomQuery, projectCustomQuery, reportStreamURL,
} from './services/api.js'

// ── helpers ────────────────────────────────────────────────────────────────
const f = (v, d = 2) => (v == null || isNaN(v) ? '—' : Number(v).toFixed(d))
const pct = (v) => (v == null || isNaN(v) ? '—' : `${Number(v) >= 0 ? '+' : ''}${Number(v).toFixed(2)}`)
const dir = (v) => (v == null ? 'flat' : v > 0 ? 'up' : v < 0 ? 'down' : 'flat')
const sc = (s) => (s == null ? 'neu' : s > 0.05 ? 'pos' : s < -0.05 ? 'neg' : 'neu')
const sl = (s) => (s == null ? 'NEU' : s > 0.05 ? 'POS' : s < -0.05 ? 'NEG' : 'NEU')
const riskCls = (r) => (r == null ? 'flat' : r >= 0.4 ? 'risk-hi' : r >= 0.2 ? 'risk-md' : 'risk-lo')
// inserted_at (microseconds since epoch) → local date/time strings (viewer's tz)
const p2 = (x) => String(x).padStart(2, '0')
function tsParts(microts) {
  const n = Number(microts)
  if (!n || isNaN(n)) return { time: '', date: '' }
  const d = new Date(n / 1000)   // JS Date renders in the viewer's local timezone
  return {
    time: `${p2(d.getHours())}:${p2(d.getMinutes())}:${p2(d.getSeconds())}`,
    date: `${d.getFullYear()}-${p2(d.getMonth() + 1)}-${p2(d.getDate())}`,
  }
}

// union two news arrays by news_id (incoming wins), newest-first. Used to merge
// live socket updates (newest page) and Load-More results (older pages) into one
// growing list without duplicates or losing already-loaded older items.
function mergeNews(incoming, existing) {
  const map = new Map()
  for (const n of existing) map.set(n.news_id || n.title, n)
  for (const n of incoming) map.set(n.news_id || n.title, n)
  return [...map.values()].sort((a, b) => (Number(b.inserted_at) || 0) - (Number(a.inserted_at) || 0))
}

// publication → capture latency: how long after the article's published time our
// scraper actually ingested it (inserted_at). Reflects real scraper freshness,
// unlike the ~1s scrape→serving pipeline latency.
function captureLatencyMs(n) {
  const pub = Date.parse(n.published || n.date)
  const ins = Number(n.inserted_at) / 1000   // micros → ms
  if (isNaN(pub) || !ins) return null
  return Math.max(0, ins - pub)
}

// pipeline latency (ms) → compact human string
function latency(ms) {
  const n = Number(ms)
  if (isNaN(n) || n < 0) return '—'
  if (n < 1000) return `${Math.round(n)}ms`
  if (n < 60000) return `${(n / 1000).toFixed(1)}s`
  if (n < 3600000) return `${Math.round(n / 60000)}m`
  return `${Math.round(n / 3600000)}h`
}

// FlashNum — remembers its previous value and briefly flashes the cell on change
// (green up / red down / amber neutral), the classic terminal tick effect.
function FlashNum({ value, digits = 2, signed = false, color = false }) {
  const prev = React.useRef(value)
  const [fl, setFl] = React.useState('')
  React.useEffect(() => {
    const p = prev.current
    if (p != null && value != null && Number(value) !== Number(p)) {
      setFl(value > p ? 'fl-up' : value < p ? 'fl-down' : 'fl-neu')
      const t = setTimeout(() => setFl(''), 800)
      prev.current = value
      return () => clearTimeout(t)
    }
    prev.current = value
  }, [value])
  const txt = value == null || isNaN(value)
    ? '—'
    : `${signed && value >= 0 ? '+' : ''}${Number(value).toFixed(digits)}`
  const cls = color ? dir(value) : ''
  return <span className={`${cls} ${fl}`}>{txt}</span>
}

// ── Detail overlay: multi-agent reports for a company or project ─────────────
function DetailModal({ sel, onClose }) {
  const isCompany = sel?.type === 'company'
  const tabs = isCompany
    ? [['overview', 'OVERVIEW'], ['insights', 'AI INSIGHTS'], ['future', 'FUTURE IMPACT'], ['ask', 'ASK']]
    : [['overview', 'OVERVIEW'], ['report', 'AI REPORT'], ['ask', 'ASK']]
  const [tab, setTab] = React.useState('overview')
  const [cache, setCache] = React.useState({})     // tab -> {loading, html, data}
  const [qa, setQa] = React.useState([])           // ask history
  const [q, setQ] = React.useState('')
  const [asking, setAsking] = React.useState(false)
  const [elapsed, setElapsed] = React.useState(0)

  React.useEffect(() => { setTab('overview'); setCache({}); setQa([]); setQ('') }, [sel?.id, sel?.type])

  // lazy-load a tab the first time it's opened
  React.useEffect(() => {
    if (!sel || tab === 'ask' || cache[tab]) return
    // OVERVIEW: plain fetch of details
    if (tab === 'overview') {
      let alive = true
      setCache((c) => ({ ...c, overview: { loading: true } }))
      const run = async () => {
        try {
          const r = isCompany ? await getCompanyDetails(sel.id) : await getProjectDetails(sel.id)
          if (!alive) return
          setCache((c) => ({ ...c, overview: { loading: false, data: r?.data || {}, err: r?.success === false ? (r.error || 'failed') : null } }))
        } catch { if (alive) setCache((c) => ({ ...c, overview: { loading: false, err: 'request failed' } })) }
      }
      run()
      return () => { alive = false }
    }
    // REPORT tabs: stream the agent trace live via SSE
    setCache((c) => ({ ...c, [tab]: { loading: true, trace: [] } }))
    const url = reportStreamURL(sel.type, sel.id, tab)
    const es = new EventSource(url)
    es.onmessage = (e) => {
      let ev
      try { ev = JSON.parse(e.data) } catch { return }
      if (ev.type === 'final_html') {
        setCache((c) => ({ ...c, [tab]: { ...(c[tab] || {}), loading: false, html: ev.html } }))
        es.close()
      } else {
        setCache((c) => ({ ...c, [tab]: { ...(c[tab] || {}), trace: [...((c[tab] || {}).trace || []), ev] } }))
      }
    }
    es.onerror = () => {
      es.close()
      setCache((c) => {
        const cur = c[tab] || {}
        if (cur.html) return c
        return { ...c, [tab]: { ...cur, loading: false, err: cur.trace?.length ? null : 'stream error' } }
      })
    }
    return () => es.close()
  }, [tab, sel])

  async function ask() {
    const text = q.trim()
    if (!text || asking) return
    setQ(''); setQa((a) => [...a, { role: 'user', text }]); setAsking(true)
    try {
      const r = isCompany ? await companyCustomQuery(sel.id, text) : await projectCustomQuery(sel.id, text)
      setQa((a) => [...a, { role: 'bot', html: r?.data?.answer || r?.error || 'No answer.' }])
    } catch { setQa((a) => [...a, { role: 'bot', html: 'Request failed.' }]) }
    setAsking(false)
  }

  const cur = cache[tab] || {}
  React.useEffect(() => {
    if (!cur.loading) { setElapsed(0); return }
    const id = setInterval(() => setElapsed((e) => e + 1), 1000)
    return () => clearInterval(id)
  }, [cur.loading, tab])

  if (!sel) return null
  const ov = cache.overview?.data || {}
  return (
    <div className="modal-back" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-hdr">
          <span>{isCompany ? '◆ COMPANY' : '◆ CARBON PROJECT'} — {sel.name || sel.id} <span className="modal-sub">{sel.id}</span></span>
          <span className="modal-x" onClick={onClose}>✕</span>
        </div>
        <div className="modal-tabs">
          {tabs.map(([k, label]) => (
            <span key={k} className={`mtab ${tab === k ? 'on' : ''}`} onClick={() => setTab(k)}>{label}</span>
          ))}
        </div>
        <div className="modal-body">
          {tab === 'overview' && (
            cur.loading ? <div className="empty">loading…</div> :
            <div className="ov">
              {(isCompany
                ? [['Name', ov.name], ['Ticker', ov.ticker], ['Industry', ov.industry], ['Stock Price', ov.stock_price != null ? '$' + ov.stock_price : null], ['Market Cap', ov.market_cap], ['ESG Rating', ov.esg_rating], ['Green Innovation Index', ov.gii_score != null ? ov.gii_score + '/100' : null], ['Website', ov.website]]
                : [['Project', ov.name], ['Country', ov.country], ['Region', ov.region], ['Proponent', ov.proponent], ['Category', ov.category], ['Methodology', ov.methodology], ['Est. Annual Reductions', ov.est_annual_reductions ? ov.est_annual_reductions + ' tCO₂e/yr' : null], ['Spot Price', ov.best_price > 0 ? '$' + Number(ov.best_price).toFixed(2) + '/tCO₂e · ' + (ov.listing_count || 0) + ' listings' : 'not traded (registry only)'], ['Registry Status', ov.registry_status]]
              ).filter(([, v]) => v != null && v !== '').map(([k, v]) => (
                <div className="ovrow" key={k}><span className="ovk">{k}</span><span className="ovv">{v}</span></div>
              ))}
              {isCompany && ov.description && <p className="ovdesc">{ov.description}</p>}
            </div>
          )}
          {(tab === 'insights' || tab === 'future' || tab === 'report') && (
            <>
              {cur.trace?.length > 0 && (
                <div className="trace">
                  {cur.trace.map((t, i) => (
                    <div key={i} className={`trline ${t.type}`}>
                      {t.type === 'tool'
                        ? <><span className="trtag">🔎 {t.tool}</span> {t.query}</>
                        : <><span className="trtag ok">📄 {t.tool} found</span> {t.summary}</>}
                    </div>
                  ))}
                </div>
              )}
              {cur.loading && <div className="empty">🤖 agents working… {elapsed}s <span style={{ fontSize: 10.5 }}>(live steps above)</span></div>}
              {!cur.loading && cur.err && <div className="empty">Error: {cur.err}</div>}
              {!cur.loading && cur.html && <div className="report" dangerouslySetInnerHTML={{ __html: cur.html }} />}
            </>
          )}
          {tab === 'ask' && (
            <div className="askwrap">
              <div className="askhist">
                {qa.length === 0 && <div className="empty">Ask anything about {sel.name || sel.id}.</div>}
                {qa.map((m, i) => (
                  <div key={i} className={`ai-msg ${m.role}`}>
                    {m.role === 'user'
                      ? <div className="ai-bubble">{m.text}</div>
                      : <div className="ai-bubble" dangerouslySetInnerHTML={{ __html: m.html }} />}
                  </div>
                ))}
                {asking && <div className="ai-msg bot"><div className="ai-bubble ai-typing">thinking…</div></div>}
              </div>
              <div className="ai-input">
                <input value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && ask()} placeholder={`Ask about ${sel.name || sel.id}…`} />
                <button onClick={ask} disabled={asking}>ASK</button>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

// ── AI agent chat (EcoInvest assistant) ──────────────────────────────────────
function Assistant() {
  const [open, setOpen] = React.useState(false)
  const [msgs, setMsgs] = React.useState([
    { role: 'bot', html: 'EcoInvest AI online. Ask about the carbon index, spot prices, companies, or news.' },
  ])
  const [input, setInput] = React.useState('')
  const [busy, setBusy] = React.useState(false)
  const bodyRef = React.useRef(null)

  React.useEffect(() => {
    if (bodyRef.current) bodyRef.current.scrollTop = bodyRef.current.scrollHeight
  }, [msgs, open, busy])

  async function send() {
    const q = input.trim()
    if (!q || busy) return
    setInput('')
    setMsgs((m) => [...m, { role: 'user', html: q }])
    setBusy(true)
    try {
      const html = await sendChat(q)
      setMsgs((m) => [...m, { role: 'bot', html }])
    } catch {
      setMsgs((m) => [...m, { role: 'bot', html: 'Error reaching AI service.' }])
    }
    setBusy(false)
  }

  if (!open) return <button className="ai-fab" onClick={() => setOpen(true)}>◆ ASK AI</button>
  return (
    <div className="ai-chat">
      <div className="ai-hdr">EcoInvest AI <span className="ai-x" onClick={() => setOpen(false)}>✕</span></div>
      <div className="ai-body" ref={bodyRef}>
        {msgs.map((m, i) => (
          <div key={i} className={`ai-msg ${m.role}`}>
            <div className="ai-bubble" dangerouslySetInnerHTML={{ __html: m.html }} />
          </div>
        ))}
        {busy && <div className="ai-msg bot"><div className="ai-bubble ai-typing">thinking…</div></div>}
      </div>
      <div className="ai-input">
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && send()}
          placeholder="Ask about carbon credits, prices, news…"
        />
        <button onClick={send} disabled={busy}>SEND</button>
      </div>
    </div>
  )
}

function Panel({ title, count, children, cls = '' }) {
  return (
    <section className={`panel ${cls}`}>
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
function CompanyTable({ items, onSelect }) {
  if (!items.length) return <Empty w="company risk" />
  const rows = [...items].sort((a, b) => (b.risk_score || 0) - (a.risk_score || 0))
  return (
    <table>
      <thead><tr>
        <th className="l">TKR</th><th>LAST</th><th>CHG%</th><th>RISK</th><th>VEL</th><th>CONF</th><th>24H</th><th>SENT</th>
      </tr></thead>
      <tbody>{rows.map((c) => (
        <tr key={c.ticker} className="clik" onClick={() => onSelect?.({ type: 'company', id: c.ticker, name: c.company_name || c.ticker })}>
          <td className="l sym">{c.ticker}</td>
          <td><FlashNum value={c.stock_price} digits={2} /></td>
          <td className={dir(c.change_percent)}><FlashNum value={c.change_percent} digits={2} signed /></td>
          <td className={riskCls(c.risk_score)}><FlashNum value={c.risk_score} digits={3} /></td>
          <td><FlashNum value={c.velocity} digits={2} /></td>
          <td><FlashNum value={c.confidence} digits={2} /></td>
          <td><FlashNum value={c.articles_last_24h ?? c.article_count} digits={0} /></td>
          <td className={dir(c.rolling_sentiment)}><FlashNum value={c.rolling_sentiment} digits={2} /></td>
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

// Compact number: 12.3K / 4.5M
function humanNum(n) {
  const v = Number(n) || 0
  if (v >= 1e9) return (v / 1e9).toFixed(1) + 'B'
  if (v >= 1e6) return (v / 1e6).toFixed(1) + 'M'
  if (v >= 1e3) return (v / 1e3).toFixed(1) + 'K'
  return v.toFixed(0)
}

// FLAGSHIP — live Carbon Credit Index by category (Verra registry ⨝ Carbonmark
// real marketplace prices). Floor = cheapest best-ask; AVG = mean best-ask.
function CarbonIndex({ items }) {
  if (!items.length) return <Empty w="carbon index (awaiting Carbonmark join)" />
  const rows = [...items].sort((a, b) => (b.market_value || 0) - (a.market_value || 0))
  return (
    <table>
      <thead><tr>
        <th className="l">CATEGORY</th><th>FLOOR $/t</th><th>AVG $/t</th>
        <th>SUPPLY</th><th>MKT VAL</th><th>PROJ</th><th>LIST</th>
      </tr></thead>
      <tbody>{rows.map((c) => (
        <tr key={c.category}>
          <td className="l sym" style={{ maxWidth: 170, overflow: 'hidden', textOverflow: 'ellipsis' }}>{c.category}</td>
          <td className="up">${f(c.floor_price, 2)}</td>
          <td>${f(c.avg_price, 2)}</td>
          <td style={{ color: 'var(--muted)' }}>{humanNum(c.total_supply)}</td>
          <td className="up">${humanNum(c.market_value)}</td>
          <td style={{ color: 'var(--cyan)' }}>{c.project_count}</td>
          <td style={{ color: 'var(--muted)' }}>{c.total_listings}</td>
        </tr>
      ))}</tbody>
    </table>
  )
}

// Registry projects, enriched with real Carbonmark spot where traded.
function ProjectsTable({ items, onSelect }) {
  if (!items.length) return <Empty w="projects" />
  const rows = [...items]
    .sort((a, b) => (b.best_price > 0) - (a.best_price > 0) || (b.listing_count || 0) - (a.listing_count || 0))
    .slice(0, 120)
  return (
    <table>
      <thead><tr>
        <th className="l">PROJECT</th><th className="l">CAT</th><th className="l">COUNTRY</th><th>SPOT $/t</th><th>STATUS</th>
      </tr></thead>
      <tbody>{rows.map((p) => {
        const traded = p.best_price > 0
        return (
          <tr key={p.project_id || p.id} className="clik" onClick={() => onSelect?.({ type: 'project', id: p.project_id || p.id, name: p.project_name || p.name })}>
            <td className="l" style={{ maxWidth: 210, overflow: 'hidden', textOverflow: 'ellipsis' }}>{p.project_name || p.name}</td>
            <td className="l" style={{ color: 'var(--violet)', fontSize: 10 }}>{p.category}</td>
            <td className="l" style={{ color: 'var(--muted)' }}>{p.country}</td>
            <td className={traded ? 'up' : 'flat'}>{traded ? '$' + f(p.best_price, 2) : '—'}</td>
            <td style={{ fontSize: 9.5 }}>
              {traded
                ? <span className="tag pos">TRADED·{p.listing_count}</span>
                : <span className="tag neu" style={{ color: 'var(--muted)' }}>REGISTRY</span>}
            </td>
          </tr>
        )
      })}</tbody>
    </table>
  )
}

function News({ items, onLoadMore, loadingMore, impactMap }) {
  const seen = React.useRef(null)
  // newest-first, defensively (backend already sorts inserted_at DESC)
  const rows = [...items].sort((a, b) => (Number(b.inserted_at) || 0) - (Number(a.inserted_at) || 0))
  // ids present before this render; null on very first paint so we don't flash all
  const prevSeen = seen.current
  React.useEffect(() => { seen.current = new Set(rows.map((n) => n.news_id || n.title)) })
  if (!rows.length) return <Empty w="live news" />
  const isNew = (id) => prevSeen != null && !prevSeen.has(id)
  return (
    <div className="news">{rows.map((n) => {
      const t = tsParts(n.inserted_at)
      return (
      <div className={`n ${isNew(n.news_id || n.title) ? 'new' : ''}`} key={n.news_id || n.title}>
        <div className="h"><span className="ntime" title={`${t.date} ${t.time}`}>{t.time}</span>{n.link ? <a href={n.link} target="_blank" rel="noreferrer">{n.title}</a> : n.title}</div>
        <div className="m">
          <span>{t.date}</span>
          <span>{n.source}</span>
          <span className={`tag ${n.classification === 'company' ? 'company' : 'macro'}`}>{n.classification === 'company' ? (n.ticker || 'CO') : (n.theme || 'MACRO')}</span>
          <span className={`tag ${sc(n.sentiment_score)}`}>{sl(n.sentiment_score)}</span>
          {(() => {
            const imp = impactMap && n.news_id ? impactMap.get(n.news_id) : null
            if (!imp) return null
            if (imp.status !== 'MEASURED') {
              return <span className="react pend" title={`price reaction pending · ${imp.market_session}`}>Δ pend{imp.market_session !== 'REGULAR' ? '·' + imp.market_session.toLowerCase().replace('_', '') : ''}</span>
            }
            const r = Number(imp.reaction_pct) || 0
            return <span className={`react ${r > 0 ? 'up' : r < 0 ? 'down' : 'flat'}`}
              title={`${imp.ticker}: ${f(imp.price_before, 2)} → ${f(imp.price_after, 2)} in ${imp.market_session}`}>
              Δ {r >= 0 ? '+' : ''}{r.toFixed(2)}%</span>
          })()}
          {(() => {
            const cl = captureLatencyMs(n)
            return cl != null ? <span className="lat" title="publication → captured by scraper (RSS poll lag)">⚡ {latency(cl)}</span> : null
          })()}
        </div>
      </div>
      )
    })}
      <div className="loadmore" onClick={loadingMore ? undefined : onLoadMore}>
        {loadingMore ? '· loading ·' : '▾ load 50 older'}
      </div>
    </div>
  )
}

function ImpactTable({ items }) {
  if (!items.length) return <Empty w="price reactions (measured a few min after each company headline)" />
  // newest headline first — tracks the live feed; latest show PENDING, then flip
  const rows = [...items].sort((a, b) => (Number(b.published_at) || 0) - (Number(a.published_at) || 0))
  const sessCls = (s) => (s === 'REGULAR' ? 'up' : s === 'WEEKEND' ? 'down' : 'flat')
  return (
    <table>
      <thead><tr>
        <th className="l">TKR</th><th className="l">HEADLINE</th><th>SENT</th><th>BEFORE</th><th>AFTER</th><th>REACT%</th><th className="l">SESSION</th>
      </tr></thead>
      <tbody>{rows.map((e) => (
        <tr key={e.news_id}>
          <td className="l sym">{e.ticker}</td>
          <td className="l" style={{ maxWidth: 260, overflow: 'hidden', textOverflow: 'ellipsis' }}>{e.title}</td>
          <td className={dir(e.sentiment_score)} title={sl(e.sentiment_score)}>{f(e.sentiment_score, 2)}</td>
          <td>{f(e.price_before, 2)}</td>
          <td>{f(e.price_after, 2)}</td>
          <td className={dir(e.reaction_pct)}>{e.status === 'PENDING' ? '· pend ·' : `${(Number(e.reaction_pct) >= 0 ? '+' : '')}${f(e.reaction_pct, 2)}`}</td>
          <td className="l"><span className={`tag ${sessCls(e.market_session)}`}>{e.market_session}</span></td>
        </tr>
      ))}</tbody>
    </table>
  )
}

// ── app ───────────────────────────────────────────────────────────────────────
export default function App() {
  const [live, setLive] = React.useState(false)
  const [clock, setClock] = React.useState(new Date())
  const [analytics, setAnalytics] = React.useState(null)
  const [news, setNews] = React.useState([])
  const [loadingMore, setLoadingMore] = React.useState(false)
  const newsRef = React.useRef([])
  newsRef.current = news
  const [companies, setCompanies] = React.useState([])
  const [macro, setMacro] = React.useState([])
  const [highImpact, setHighImpact] = React.useState([])
  const [projects, setProjects] = React.useState([])
  const [impact, setImpact] = React.useState([])
  const [carbonIndex, setCarbonIndex] = React.useState([])
  const [sel, setSel] = React.useState(null)   // {type,id,name} for detail modal

  React.useEffect(() => {
    getAnalytics().then(setAnalytics).catch(() => {})
    getEnrichedNews(50).then(setNews).catch(() => {})
    getCompanyRisk(60).then(setCompanies).catch(() => {})
    getMacroTrends(30).then(setMacro).catch(() => {})
    getHighImpact(20).then(setHighImpact).catch(() => {})
    getProjects(200).then(setProjects).catch(() => {})
    getNewsImpact(50).then(setImpact).catch(() => {})
    getCarbonIndex(50).then(setCarbonIndex).catch(() => {})

    connectSocket(setLive)
    // live update: merge the newest page into whatever is loaded (keeps older
    // Load-More'd items, prepends genuinely new articles, dedupes by news_id)
    onUpdate(CHANNEL.news, (rows) => setNews((prev) => mergeNews(rows, prev)))
    onUpdate(CHANNEL.company, (rows) => setCompanies(rows))
    onUpdate(CHANNEL.macro, (rows) => setMacro(rows))
    onUpdate(CHANNEL.highImpact, (rows) => setHighImpact(rows))
    onUpdate(CHANNEL.projects, (rows) => setProjects(rows))
    onUpdate(CHANNEL.impact, (rows) => setImpact(rows))
    onUpdate(CHANNEL.carbonIndex, (rows) => setCarbonIndex(rows))

    const t = setInterval(() => setClock(new Date()), 1000)
    return () => clearInterval(t)
  }, [])

  const loadMore = React.useCallback(async () => {
    const cur = newsRef.current
    if (!cur.length) return
    const oldest = cur.reduce((m, n) => Math.min(m, Number(n.inserted_at) || Infinity), Infinity)
    if (!isFinite(oldest)) return
    setLoadingMore(true)
    try {
      const older = await getEnrichedNews(50, oldest)
      if (older.length) setNews((prev) => mergeNews(older, prev))
    } catch { /* ignore */ } finally {
      setLoadingMore(false)
    }
  }, [])

  // news_id → price-reaction, for inline display in the live feed
  const impactMap = React.useMemo(() => {
    const m = new Map()
    for (const i of impact) if (i.news_id) m.set(i.news_id, i)
    return m
  }, [impact])

  const sent = analytics?.news?.by_sentiment || {}
  const totalNews = analytics?.news?.total ?? news.length
  // VCM headline: cheapest floor across categories, total traded market value,
  // and count of actively-traded projects.
  const vcmFloor = carbonIndex.reduce((m, c) => (c.floor_price > 0 ? Math.min(m, c.floor_price) : m), Infinity)
  const vcmMktValue = carbonIndex.reduce((s, c) => s + (Number(c.market_value) || 0), 0)
  const tradedProjects = projects.filter((p) => p.best_price > 0).length
  const tz = (() => { try { return Intl.DateTimeFormat().resolvedOptions().timeZone } catch { return 'local' } })()
  const ts = `${clock.getFullYear()}-${p2(clock.getMonth() + 1)}-${p2(clock.getDate())} ${p2(clock.getHours())}:${p2(clock.getMinutes())}:${p2(clock.getSeconds())} ${tz}`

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
          <div className="stat"><div className="k">VCM Floor $/tCO₂e</div><div className="v up">{vcmFloor === Infinity ? '—' : '$' + f(vcmFloor, 2)}</div><div className="s">cheapest best-ask</div></div>
          <div className="stat"><div className="k">Traded Mkt Value</div><div className="v">${humanNum(vcmMktValue)}</div><div className="s">{tradedProjects} traded · {carbonIndex.length} categories</div></div>
          <div className="stat"><div className="k">Registry Projects</div><div className="v">{projects.length}</div><div className="s">Verra VCS · {companies.length} carbon equities</div></div>
          <div className="stat"><div className="k">News Sentiment</div><div className="v" style={{ fontSize: 16 }}><span className="up">{sent.positive ?? 0}▲</span> <span style={{ color: 'var(--muted)' }}>{sent.neutral ?? 0}■</span> <span className="down">{sent.negative ?? 0}▼</span></div><div className="s">{totalNews} recent · {macro.length} themes</div></div>
        </div>

        <div className="grid">
          <div className="band">Carbon Market</div>
          <Panel title="◆ Carbon Credit Index — VCM benchmark (Verra ⨝ Carbonmark)" count={carbonIndex.length} cls="span2"><CarbonIndex items={carbonIndex} /></Panel>
          <Panel title="Carbon Projects — live spot & registry" count={projects.length}><ProjectsTable items={projects} onSelect={setSel} /></Panel>

          <div className="band">Market Intelligence</div>
          <Panel title="Live News" count={news.length}><News items={news} onLoadMore={loadMore} loadingMore={loadingMore} impactMap={impactMap} /></Panel>
          <Panel title="Macro Trends — policy & themes" count={macro.length}><MacroTable items={macro} /></Panel>
          <Panel title="High-Impact Events" count={highImpact.length}><HighImpactTable items={highImpact} /></Panel>

          <div className="band">Carbon-Economy Equities</div>
          <Panel title="Company Risk — carbon-exposed tickers" count={companies.length} cls="span3"><CompanyTable items={companies} onSelect={setSel} /></Panel>
        </div>
      </div>

      <div className="fnbar">
        <span className="f"><b>F1</b> INDEX</span>
        <span className="f"><b>F2</b> PROJECTS</span>
        <span className="f"><b>F3</b> NEWS</span>
        <span className="f"><b>F4</b> MACRO</span>
        <span className="f"><b>F5</b> EQUITIES</span>
        <span className="spacer" />
        <span className={`live ${live ? '' : 'off'}`}>{live ? '● LIVE — streaming' : '● OFFLINE'}</span>
      </div>
      <Assistant />
      <DetailModal sel={sel} onClose={() => setSel(null)} />
    </div>
  )
}
