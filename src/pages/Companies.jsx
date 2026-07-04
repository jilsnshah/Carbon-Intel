import React from 'react'
import { useNavigate } from 'react-router-dom'
import { ChevronRight, Search } from 'lucide-react'
import { useData } from '../DataContext.jsx'
import { Card } from '../components/ui.jsx'
import { f, dir, riskCls, FlashNum } from '../lib.jsx'

export default function Companies() {
  const { companies } = useData()
  const nav = useNavigate()
  const [q, setQ] = React.useState('')
  const [sort, setSort] = React.useState('risk_score')

  const rows = companies
    .filter((c) => !q || (c.ticker || '').toLowerCase().includes(q.toLowerCase()) || (c.company_name || '').toLowerCase().includes(q.toLowerCase()))
    .sort((a, b) => (b[sort] || 0) - (a[sort] || 0))

  const Th = ({ k, children }) => (
    <th className="sortable" onClick={() => setSort(k)}>{children}{sort === k ? ' ↓' : ''}</th>
  )

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Companies</h1>
          <div className="sub">Carbon-exposed equities — click any row for an AI analysis report</div>
        </div>
      </div>
      <div className="filters">
        <div style={{ position: 'relative', flex: 1, maxWidth: 320 }}>
          <Search size={15} style={{ position: 'absolute', left: 11, top: 10, color: 'var(--muted)' }} />
          <input className="input" style={{ paddingLeft: 32 }} placeholder="Search ticker or name…" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
      </div>
      <Card>
        <div className="tbl-wrap">
          <table>
            <thead><tr>
              <th className="l">Ticker</th><th className="l">Company</th><Th k="stock_price">Last</Th>
              <Th k="change_percent">Chg%</Th><Th k="risk_score">Risk</Th><Th k="velocity">Velocity</Th>
              <Th k="article_count">24h News</Th><Th k="source_count">Sources</Th>
              <Th k="sentiment_24h">Sent 24h</Th><Th k="confidence">Conf</Th><th></th>
            </tr></thead>
            <tbody>
              {rows.map((c) => (
                <tr key={c.ticker} className="clik" onClick={() => nav(`/company/${c.ticker}`)}>
                  <td className="l sym">{c.ticker}</td>
                  <td className="l muted" style={{ maxWidth: 220, overflow: 'hidden', textOverflow: 'ellipsis' }}>{c.company_name || '—'}</td>
                  <td><FlashNum value={c.stock_price} digits={2} /></td>
                  <td className={dir(c.change_percent)}><FlashNum value={c.change_percent} digits={2} signed suffix="%" /></td>
                  <td className={riskCls(c.risk_score)}>{f(c.risk_score, 3)}</td>
                  <td>{f(c.velocity, 2)}</td>
                  <td>{c.article_count ?? '—'}</td>
                  <td className="muted">{c.source_count ?? '—'}</td>
                  <td className={dir(c.sentiment_24h ?? c.rolling_sentiment)}>{f(c.sentiment_24h ?? c.rolling_sentiment, 3)}</td>
                  <td>{f(c.confidence, 2)}</td>
                  <td><ChevronRight size={15} className="chev" /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  )
}
