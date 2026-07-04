// Carbon Intelligence API client — REST + Socket.IO.
// Built against the Phase 8/9 serving-DB contracts. Initial state comes from the
// /api/intelligence/* + /api/news/enriched + /api/projects endpoints (raw serving
// column shape); live updates arrive on the matching *_updated socket channels
// with the identical row shape, so components can treat both the same way.

import { io } from 'socket.io-client'

const API_BASE = import.meta.env.VITE_API_URL || 'http://localhost:5001'
const WS_URL = import.meta.env.VITE_WS_URL || 'http://localhost:5001'

async function getJSON(path) {
  const res = await fetch(`${API_BASE}${path}`)
  if (!res.ok) throw new Error(`${path} -> ${res.status}`)
  return res.json()
}

// ---- REST (initial load) ----------------------------------------------------
export const getAnalytics = () => getJSON('/api/analytics')
export const getEnrichedNews = (limit = 50, before = null) =>
  getJSON(`/api/news/enriched?limit=${limit}${before ? `&before=${before}` : ''}`).then((d) => d.articles || [])
export const getCompanyRisk = (limit = 50) =>
  getJSON(`/api/intelligence/company-risk?limit=${limit}`).then((d) => d.companies || [])
export const getMacroTrends = (limit = 30) =>
  getJSON(`/api/intelligence/macro-trends?limit=${limit}`).then((d) => d.themes || [])
export const getHighImpact = (limit = 20) =>
  getJSON(`/api/intelligence/high-impact?limit=${limit}`).then((d) => d.events || [])
export const getProjects = (limit = 200) =>
  getJSON(`/api/projects?limit=${limit}`).then((d) => d.data || [])
export const getNewsImpact = (limit = 50) =>
  getJSON(`/api/news/impact?limit=${limit}`).then((d) => d.impacts || [])
export const getCarbonIndex = (limit = 50) =>
  getJSON(`/api/carbon/index?limit=${limit}`).then((d) => d.index || [])
export const getMacroTheme = (theme) => getJSON(`/api/macro/${encodeURIComponent(theme)}`).then((d) => d.data || null)
export const getMacroNews = (theme, limit = 200) =>
  getJSON(`/api/macro/${encodeURIComponent(theme)}/news?limit=${limit}`).then((d) => d.articles || [])

// ---- Detail-page multi-agent reports ---------------------------------------
export const getCompanyDetails = (t) => getJSON(`/api/company/${encodeURIComponent(t)}`)
export const getCompanyNews = (t, limit = 200) => getJSON(`/api/company/${encodeURIComponent(t)}/news?limit=${limit}`).then((d) => d.articles || [])
export const getCompanyInsights = (t) => getJSON(`/api/company/${encodeURIComponent(t)}/insights`)
export const getCompanyFutureImpact = (t) => getJSON(`/api/company/${encodeURIComponent(t)}/future-impact`)
export const getProjectDetails = (id) => getJSON(`/api/project/${encodeURIComponent(id)}`)
export const getProjectReport = (id) => getJSON(`/api/project/${encodeURIComponent(id)}/report`)

async function postJSON(path, body) {
  const res = await fetch(`${API_BASE}${path}`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  })
  return res.json().catch(() => ({}))
}
// Live report: POST kicks off generation; agent steps arrive on the 'report_step'
// socket event (filtered by stream_id); the POST resolves with the final HTML.
export function runReportLive(type, id, kind, streamId) {
  const path = type === 'company'
    ? `/api/company/${encodeURIComponent(id)}/report-live`
    : `/api/project/${encodeURIComponent(id)}/report-live`
  const body = type === 'company' ? { stream_id: streamId, kind: kind === 'future' ? 'future' : 'insights' } : { stream_id: streamId }
  return postJSON(path, body)
}
const reportStepHandlers = new Set()
export function subscribeReportStep(cb) {
  reportStepHandlers.add(cb)
  return () => reportStepHandlers.delete(cb)
}
export const searchProjects = (query, limit = 12) => postJSON('/api/projects/search', { query, limit }).then((d) => d.data || [])
export const companyCustomQuery = (t, query) => postJSON(`/api/company/${encodeURIComponent(t)}/custom-query`, { query })
export const projectCustomQuery = (id, query) => postJSON(`/api/project/${encodeURIComponent(id)}/custom-query`, { query })

// ---- AI agent chat ----------------------------------------------------------
export async function sendChat(message, sessionId = 'terminal') {
  const res = await fetch(`${API_BASE}/api/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, session_id: sessionId }),
  })
  const d = await res.json().catch(() => ({}))
  return d.response || d.error || 'No response.'
}

// ---- Socket.IO (live updates) ----------------------------------------------
let socket = null
const handlers = {}

const CHANNELS = [
  'enriched_news_updated',
  'company_risk_updated',
  'macro_trends_updated',
  'high_impact_events_updated',
  'projects_updated',
  'news_impact_updated',
  'carbon_index_updated',
]

export function connectSocket(onStatus) {
  if (socket) return socket
  socket = io(WS_URL, {
    transports: ['websocket', 'polling'],
    reconnection: true,
    reconnectionDelay: 1000,
  })
  socket.on('connect', () => onStatus?.(true))
  socket.on('disconnect', () => onStatus?.(false))
  CHANNELS.forEach((ch) => {
    socket.on(ch, (payload) => handlers[ch]?.(payload?.rows || [], payload?.count))
  })
  socket.on('report_step', (p) => reportStepHandlers.forEach((h) => h(p)))
  return socket
}

// register a callback for a channel; cb(rows, count)
export function onUpdate(channel, cb) {
  handlers[channel] = cb
}

export const CHANNEL = {
  news: 'enriched_news_updated',
  company: 'company_risk_updated',
  macro: 'macro_trends_updated',
  highImpact: 'high_impact_events_updated',
  projects: 'projects_updated',
  impact: 'news_impact_updated',
  carbonIndex: 'carbon_index_updated',
}
