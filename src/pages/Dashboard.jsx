import React from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useData } from '../DataContext.jsx'
import { Card, KPI, NewsList, Empty } from '../components/ui.jsx'
import { f, pct, dir, humanNum, riskCls, FlashNum } from '../lib.jsx'

export default function Dashboard() {
  const { companies, projects, carbonIndex, news, highImpact, impactMap, analytics } = useData()
  const nav = useNavigate()
  const vcmFloor = carbonIndex.reduce((m, c) => (c.floor_price > 0 ? Math.min(m, c.floor_price) : m), Infinity)
  const traded = projects.filter((p) => p.best_price > 0).length
  const sent = analytics?.news?.by_sentiment || {}
  const movers = [...companies].sort((a, b) => Math.abs(b.change_percent || 0) - Math.abs(a.change_percent || 0)).slice(0, 6)
  const idx = [...carbonIndex].sort((a, b) => (b.market_value || 0) - (a.market_value || 0))

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Dashboard</h1>
          <div className="sub">Live voluntary carbon market intelligence — registry, marketplace, equities & news</div>
        </div>
      </div>

      <div className="grid kpis" style={{ marginBottom: 16 }}>
        <KPI k="VCM Floor $/tCO₂e" v={vcmFloor === Infinity ? '—' : '$' + f(vcmFloor, 2)} s={`${traded} traded · ${carbonIndex.length} categories`} tone="up" />
        <KPI k="Carbon Projects" v={humanNum(projects.length)} s="Verra registry ⨝ Carbonmark" />
        <KPI k="Companies Tracked" v={companies.length} s="carbon-exposed tickers" />
        <KPI k="News Sentiment" v={<span style={{ fontSize: 20 }}><span className="up">{sent.positive ?? 0}▲</span> <span className="muted">{sent.neutral ?? 0}■</span> <span className="down">{sent.negative ?? 0}▼</span></span>} s={`${analytics?.news?.total ?? news.length} recent`} />
      </div>

      <div className="grid" style={{ gridTemplateColumns: '1.3fr 1fr' }}>
        <Card title="Carbon Credit Index" link="Full index" linkTo="/index">
          <div className="tbl-wrap">
            <table>
              <thead><tr><th className="l">Category</th><th>Floor</th><th>Avg</th><th>Projects</th><th>Mkt Value</th></tr></thead>
              <tbody>
                {idx.length === 0 && <tr><td colSpan={5}><Empty>awaiting Carbonmark join…</Empty></td></tr>}
                {idx.map((c) => (
                  <tr key={c.category} className="clik" onClick={() => nav('/index')}>
                    <td className="l sym">{c.category}</td>
                    <td className="up">${f(c.floor_price, 2)}</td>
                    <td>${f(c.avg_price, 2)}</td>
                    <td>{c.project_count}</td>
                    <td className="up">${humanNum(c.market_value)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>

        <Card title="Top Movers" link="All companies" linkTo="/companies">
          <div className="tbl-wrap">
            <table>
              <thead><tr><th className="l">Ticker</th><th>Last</th><th>Chg%</th><th>Risk</th></tr></thead>
              <tbody>
                {movers.map((c) => (
                  <tr key={c.ticker} className="clik" onClick={() => nav(`/company/${c.ticker}`)}>
                    <td className="l sym">{c.ticker}</td>
                    <td><FlashNum value={c.stock_price} digits={2} /></td>
                    <td className={dir(c.change_percent)}><FlashNum value={c.change_percent} digits={2} signed suffix="%" /></td>
                    <td className={riskCls(c.risk_score)}>{f(c.risk_score, 2)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      </div>

      <div className="grid" style={{ gridTemplateColumns: '1.3fr 1fr', marginTop: 16 }}>
        <Card title="Live News" link="All news" linkTo="/news">
          <NewsList items={news} impactMap={impactMap} limit={7} />
        </Card>
        <Card title="High-Impact Events" link="Macro themes" linkTo="/macro">
          <div className="tbl-wrap">
            <table>
              <thead><tr><th className="l">Type</th><th className="l">Entity</th><th>Risk</th><th>Sent</th><th>Vel</th><th>Conf</th><th>24h</th></tr></thead>
              <tbody>
                {highImpact.length === 0 && <tr><td colSpan={7}><Empty>none</Empty></td></tr>}
                {highImpact.slice(0, 8).map((e, i) => (
                  <tr key={e.event_id || i}>
                    <td className="l"><span className={`badge ${e.event_type === 'MACRO_SURGE' ? 'amber' : 'red'}`}>{e.event_type === 'HIGH_IMPACT' ? 'RISK' : 'SURGE'}</span></td>
                    <td className="l sym">{e.event_type === 'HIGH_IMPACT' ? e.ticker : e.theme}</td>
                    <td className={riskCls(e.risk_score)}>{e.event_type === 'HIGH_IMPACT' ? f(e.risk_score, 2) : '—'}</td>
                    <td className={dir(e.rolling_sentiment)}>{f(e.rolling_sentiment, 2)}</td>
                    <td className="muted">{f(e.velocity, 2)}</td>
                    <td className="muted">{f(e.confidence, 2)}</td>
                    <td className="muted">{e.article_count ?? '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      </div>
    </div>
  )
}
