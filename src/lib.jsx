import React from 'react'
import { runReportLive, subscribeReportStep, companyCustomQuery, projectCustomQuery } from './services/api.js'

// ── formatting helpers ───────────────────────────────────────────────────────
export const f = (v, d = 2) => (v == null || isNaN(v) ? '—' : Number(v).toFixed(d))
export const pct = (v) => (v == null || isNaN(v) ? '—' : `${Number(v) >= 0 ? '+' : ''}${Number(v).toFixed(2)}%`)
export const dir = (v) => (v == null ? 'flat' : v > 0 ? 'up' : v < 0 ? 'down' : 'flat')
export const sc = (s) => (s == null ? 'neu' : s > 0.05 ? 'pos' : s < -0.05 ? 'neg' : 'neu')
export const sl = (s) => (s == null ? 'Neutral' : s > 0.05 ? 'Positive' : s < -0.05 ? 'Negative' : 'Neutral')
export const riskCls = (r) => (r == null ? 'flat' : r >= 0.4 ? 'down' : r >= 0.2 ? 'warn' : 'up')
export const p2 = (x) => String(x).padStart(2, '0')

// Google-News summaries arrive as raw HTML (an <a href> plus related-coverage
// markup). Strip all tags + decode a few entities to plain readable text.
export function stripHtml(s) {
  if (!s) return ''
  return String(s)
    .replace(/<[^>]*>/g, ' ')
    .replace(/&nbsp;/g, ' ').replace(/&amp;/g, '&').replace(/&#39;|&apos;/g, "'")
    .replace(/&quot;/g, '"').replace(/&lt;/g, '<').replace(/&gt;/g, '>')
    .replace(/https?:\/\/\S+/g, '')
    .replace(/\s+/g, ' ').trim()
}

export function humanNum(n) {
  const v = Number(n) || 0
  if (v >= 1e9) return (v / 1e9).toFixed(1) + 'B'
  if (v >= 1e6) return (v / 1e6).toFixed(1) + 'M'
  if (v >= 1e3) return (v / 1e3).toFixed(1) + 'K'
  if (v > 0 && v < 1) return v.toFixed(2)   // don't collapse small volumes to "0"
  if (v > 0 && v < 100) return v.toFixed(v < 10 ? 1 : 0)
  return v.toFixed(0)
}

export function tsParts(microts) {
  const n = Number(microts)
  if (!n || isNaN(n)) return { time: '', date: '' }
  const d = new Date(n / 1000)
  return {
    time: `${p2(d.getHours())}:${p2(d.getMinutes())}:${p2(d.getSeconds())}`,
    date: `${d.getFullYear()}-${p2(d.getMonth() + 1)}-${p2(d.getDate())}`,
  }
}

export function mergeNews(incoming, existing) {
  const map = new Map()
  for (const n of existing) map.set(n.news_id || n.title, n)
  for (const n of incoming) map.set(n.news_id || n.title, n)
  return [...map.values()].sort((a, b) => (Number(b.inserted_at) || 0) - (Number(a.inserted_at) || 0))
}

export function captureLatencyMs(n) {
  const pub = Date.parse(n.published || n.date)
  const ins = Number(n.inserted_at) / 1000
  if (isNaN(pub) || !ins) return null
  return Math.max(0, ins - pub)
}

export function latency(ms) {
  const n = Number(ms)
  if (isNaN(n) || n < 0) return '—'
  if (n < 1000) return `${Math.round(n)}ms`
  if (n < 60000) return `${(n / 1000).toFixed(1)}s`
  if (n < 3600000) return `${Math.round(n / 60000)}m`
  return `${Math.round(n / 3600000)}h`
}

// ── FlashNum: tick flash on value change ─────────────────────────────────────
export function FlashNum({ value, digits = 2, signed = false, color = false, suffix = '' }) {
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
  const txt = value == null || isNaN(value) ? '—'
    : `${signed && value >= 0 ? '+' : ''}${Number(value).toFixed(digits)}${suffix}`
  return <span className={`${color ? dir(value) : ''} ${fl}`}>{txt}</span>
}

// ── useLiveReport: run a report, stream agent steps over Socket.IO ────────────
// kind: 'analysis' (company deep) | 'report' (project). Returns {loading,trace,html,err,run}
export function useLiveReport(type, id, kind) {
  const [state, setState] = React.useState({ loading: false, trace: [], html: null, err: null, started: false })
  const busy = React.useRef(false)
  const run = React.useCallback(() => {
    if (!id || busy.current) return          // never start two concurrent streams
    busy.current = true
    setState({ loading: true, trace: [], html: null, err: null, started: true })
    const streamId = `${type}-${id}-${kind}-${Date.now()}`
    const unsub = subscribeReportStep((p) => {
      if (p.stream_id !== streamId) return
      setState((s) => ({ ...s, trace: [...s.trace, p] }))
    })
    // company deep analysis uses the 'future' multi-tool agent
    const apiKind = kind === 'analysis' ? 'future' : kind
    runReportLive(type, id, apiKind, streamId)
      .then((r) => setState((s) => ({ ...s, loading: false, html: r?.html || r?.error || 'No report.' })))
      .catch(() => setState((s) => ({ ...s, loading: false, err: 'request failed' })))
      .finally(() => { unsub(); busy.current = false })
  }, [type, id, kind])
  return { ...state, run }
}

// ── useAsk: custom Q&A thread against a company/project ───────────────────────
export function useAsk(type, id) {
  const [qa, setQa] = React.useState([])
  const [asking, setAsking] = React.useState(false)
  const ask = React.useCallback(async (text) => {
    text = (text || '').trim()
    if (!text || asking) return
    setQa((a) => [...a, { role: 'user', text }])
    setAsking(true)
    try {
      const r = type === 'company' ? await companyCustomQuery(id, text) : await projectCustomQuery(id, text)
      setQa((a) => [...a, { role: 'bot', html: r?.data?.answer || r?.error || 'No answer.' }])
    } catch { setQa((a) => [...a, { role: 'bot', html: 'Request failed.' }]) }
    setAsking(false)
  }, [type, id, asking])
  return { qa, asking, ask }
}

// live agent trace list (shared by detail pages)
export function TraceList({ trace }) {
  if (!trace?.length) return null
  return (
    <div className="trace">
      {trace.map((t, i) => (
        <div key={i} className={`trline ${t.type}`}>
          {t.type === 'tool'
            ? <><span className="trtag">🔎 {t.tool}</span> {t.query}</>
            : <><span className="trtag ok">📄 {t.tool} found</span> {t.summary}</>}
        </div>
      ))}
    </div>
  )
}
