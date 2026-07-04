import React from 'react'
import { Link, useParams } from 'react-router-dom'
import { ArrowLeft, Send } from 'lucide-react'
import { getCompanyDetails, getCompanyNews } from '../services/api.js'
import { useLiveReport, useAsk, TraceList, f } from '../lib.jsx'
import { NewsList } from '../components/ui.jsx'

function KV({ rows }) {
  return (
    <div className="kv">
      {rows.filter(([, v]) => v != null && v !== '').map(([k, v]) => (
        <div className="row" key={k}><div className="k">{k}</div><div className="v">{v}</div></div>
      ))}
    </div>
  )
}

function AskTab({ type, id }) {
  const { qa, asking, ask } = useAsk(type, id)
  const [q, setQ] = React.useState('')
  const send = () => { ask(q); setQ('') }
  return (
    <div>
      <div style={{ display: 'flex', gap: 8, marginBottom: 14, maxWidth: 620 }}>
        <input className="input" value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); send() } }} placeholder={`Ask anything about this ${type}…`} />
        <button type="button" className="btn primary" onClick={send} disabled={asking}><Send size={15} /> Ask</button>
      </div>
      {qa.length === 0 && <div className="muted" style={{ fontSize: 13.5 }}>e.g. "What are its main climate risks?" · "Summarise recent carbon news"</div>}
      <div style={{ display: 'flex', flexDirection: 'column', gap: 10, maxWidth: 780 }}>
        {qa.map((m, i) => m.role === 'user'
          ? <div key={i} style={{ fontWeight: 600 }}>› {m.text}</div>
          : <div key={i} className="report" dangerouslySetInnerHTML={{ __html: m.html }} />)}
        {asking && <div className="working"><span className="spin" /> thinking…</div>}
      </div>
    </div>
  )
}

function ReportTab({ type, id, kind }) {
  const rep = useLiveReport(type, id, kind)
  // Fire exactly once, even under StrictMode's double-invoked effect (the ref
  // persists across the two dev invocations, so we never start two streams).
  const started = React.useRef(false)
  React.useEffect(() => {
    if (started.current) return
    started.current = true
    rep.run()
  }, [])
  return (
    <div>
      {rep.started && !rep.html && <TraceList trace={rep.trace} />}
      {rep.loading && <div className="working"><span className="spin" /> agents researching &amp; writing… (steps stream above)</div>}
      {rep.err && <div className="empty">Error: {rep.err}</div>}
      {rep.html && <div className="report" dangerouslySetInnerHTML={{ __html: rep.html }} />}
    </div>
  )
}

export default function CompanyDetail() {
  const { ticker } = useParams()
  const [ov, setOv] = React.useState(null)
  const [cnews, setCnews] = React.useState(null)
  const [tab, setTab] = React.useState('overview')
  React.useEffect(() => {
    getCompanyDetails(ticker).then((r) => setOv(r?.data || {})).catch(() => setOv({}))
    getCompanyNews(ticker, 25).then(setCnews).catch(() => setCnews([]))
  }, [ticker])

  return (
    <div className="page">
      <div className="breadcrumb"><Link to="/companies"><ArrowLeft size={13} style={{ verticalAlign: '-2px' }} /> Companies</Link> / {ticker}</div>
      <div className="detail-hero">
        <div>
          <div className="big">{ov?.name || ticker} <span className="muted" style={{ fontSize: 18 }}>{ov?.ticker || ticker}</span></div>
          <div className="muted">{ov?.industry || 'Company'}</div>
        </div>
        {ov?.stock_price != null && (
          <div style={{ marginLeft: 'auto', textAlign: 'right' }}>
            <div style={{ fontSize: 24, fontWeight: 800 }}>${f(ov.stock_price, 2)}</div>
            <div className="muted">{ov.esg_rating && `ESG ${ov.esg_rating}`}</div>
          </div>
        )}
      </div>

      <div className="tabs">
        {[['overview', 'Overview'], ['analysis', 'AI Analysis'], ['ask', 'Ask']].map(([k, l]) => (
          <div key={k} className={`tab ${tab === k ? 'on' : ''}`} onClick={() => setTab(k)}>{l}</div>
        ))}
      </div>

      {tab === 'overview' && (!ov ? <div className="working"><span className="spin" /> loading…</div> : (
        <div style={{ maxWidth: 620 }}>
          <KV rows={[
            ['Name', ov.name], ['Ticker', ov.ticker], ['Industry', ov.industry],
            ['Stock Price', ov.stock_price != null ? '$' + f(ov.stock_price, 2) : null],
            ['Market Cap', ov.market_cap], ['ESG Rating', ov.esg_rating],
            ['Website', ov.website ? <a href={ov.website} target="_blank" rel="noreferrer">{ov.website}</a> : null],
          ]} />
          {ov.description && <p style={{ marginTop: 16, lineHeight: 1.6, color: 'var(--text)' }}>{ov.description}</p>}
          <button className="btn primary" style={{ marginTop: 16 }} onClick={() => setTab('analysis')}>Generate AI analysis →</button>
          <div style={{ marginTop: 24 }}>
            <h3 style={{ margin: '0 0 6px', fontSize: 15 }}>News — last 24h {cnews ? `(${cnews.length})` : ''}</h3>
            <div className="card">
              {cnews == null ? <div className="empty">loading…</div>
                : cnews.length === 0 ? <div className="empty">No company-tagged news for {ticker} in the last 24h.</div>
                : <NewsList items={cnews} />}
            </div>
          </div>
        </div>
      ))}
      {tab === 'analysis' && <ReportTab type="company" id={ticker} kind="analysis" />}
      {tab === 'ask' && <AskTab type="company" id={ticker} />}
    </div>
  )
}
export { AskTab, ReportTab, KV }
