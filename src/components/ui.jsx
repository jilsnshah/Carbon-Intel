import React from 'react'
import { Link } from 'react-router-dom'
import { f, sc, sl, tsParts, captureLatencyMs, latency, stripHtml } from '../lib.jsx'

export function Card({ title, link, linkTo, children, right }) {
  return (
    <div className="card">
      {(title || right) && (
        <div className="card-head">
          <h3>{title}</h3>
          {right || (link && linkTo && <Link className="link" to={linkTo}>{link} →</Link>)}
        </div>
      )}
      <div className="card-body">{children}</div>
    </div>
  )
}

export function KPI({ k, v, s, tone }) {
  return (
    <div className="card kpi">
      <div className="k">{k}</div>
      <div className={`v ${tone || ''}`}>{v}</div>
      {s && <div className="s">{s}</div>}
    </div>
  )
}

export function Empty({ children }) { return <div className="empty">{children}</div> }

// Reaction pill from the impact map (news → price reaction)
export function ReactionPill({ imp }) {
  if (!imp) return null
  if (imp.status === 'MEASURED') {
    const up = (imp.reaction_pct || 0) >= 0
    const ba = imp.price_before > 0 && imp.price_after > 0
      ? `$${f(imp.price_before, 2)} → $${f(imp.price_after, 2)}` : ''
    return <span className={`react ${up ? 'up' : 'down'}`} title={ba}>Δ {up ? '+' : ''}{f(imp.reaction_pct, 2)}%{ba && <span className="muted" style={{ marginLeft: 4, fontWeight: 400 }}>{ba}</span>}</span>
  }
  const after = imp.market_session && imp.market_session !== 'REGULAR'
  return <span className="react pend">Δ pending{after ? '·after-hrs' : ''}</span>
}

export function NewsList({ items, impactMap, onLoadMore, loadingMore, limit }) {
  const rows = limit ? items.slice(0, limit) : items
  if (!rows.length) return <Empty>awaiting live news…</Empty>
  return (
    <div>
      {rows.map((n) => {
        const t = tsParts(n.inserted_at)
        const lat = captureLatencyMs(n)
        const imp = impactMap && n.news_id ? impactMap.get(n.news_id) : null
        const sum = stripHtml(n.summary)
        const showSum = sum && sum.length > 20 && !sum.startsWith((n.title || '').slice(0, 25))
        return (
          <div className="news-item" key={n.news_id || n.title}>
            <div className="h">{n.link ? <a href={n.link} target="_blank" rel="noreferrer">{n.title}</a> : n.title}</div>
            {showSum && (
              <div className="muted" style={{ fontSize: 12.5, lineHeight: 1.45, margin: '2px 0 4px', display: '-webkit-box', WebkitLineClamp: 2, WebkitBoxOrient: 'vertical', overflow: 'hidden' }}>{sum}</div>
            )}
            <div className="m">
              <span className="ntime">{t.time}</span>
              <span className="muted">{n.source}</span>
              <span className={`tag ${n.classification === 'company' ? 'company' : 'macro'}`}>{n.classification === 'company' ? (n.ticker || 'company') : (n.theme || 'macro')}</span>
              <span className={`tag ${sc(n.sentiment_score)}`}>{sl(n.sentiment_score)} {n.sentiment_score != null ? (n.sentiment_score >= 0 ? '+' : '') + Number(n.sentiment_score).toFixed(2) : ''}</span>
              {imp && <ReactionPill imp={imp} />}
              {lat != null && <span className="muted" style={{ marginLeft: 'auto' }}>⚡ {latency(lat)}</span>}
            </div>
          </div>
        )
      })}
      {onLoadMore && (
        <div className="loadmore" onClick={onLoadMore}>{loadingMore ? 'loading…' : 'Load older news'}</div>
      )}
    </div>
  )
}
