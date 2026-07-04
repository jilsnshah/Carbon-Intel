import React from 'react'
import {
  getAnalytics, getEnrichedNews, getCompanyRisk, getMacroTrends, getHighImpact, getProjects,
  getNewsImpact, getCarbonIndex, connectSocket, onUpdate, CHANNEL,
} from './services/api.js'
import { mergeNews } from './lib.jsx'

const Ctx = React.createContext(null)
export const useData = () => React.useContext(Ctx)

export function DataProvider({ children }) {
  const [live, setLive] = React.useState(false)
  const [analytics, setAnalytics] = React.useState(null)
  const [news, setNews] = React.useState([])
  const [loadingMore, setLoadingMore] = React.useState(false)
  const [companies, setCompanies] = React.useState([])
  const [macro, setMacro] = React.useState([])
  const [highImpact, setHighImpact] = React.useState([])
  const [projects, setProjects] = React.useState([])
  const [impact, setImpact] = React.useState([])
  const [carbonIndex, setCarbonIndex] = React.useState([])
  const newsRef = React.useRef([])
  newsRef.current = news

  React.useEffect(() => {
    getAnalytics().then(setAnalytics).catch(() => {})
    getEnrichedNews(50).then(setNews).catch(() => {})
    getCompanyRisk(60).then(setCompanies).catch(() => {})
    getMacroTrends(30).then(setMacro).catch(() => {})
    getHighImpact(20).then(setHighImpact).catch(() => {})
    getProjects(6000).then(setProjects).catch(() => {})
    getNewsImpact(50).then(setImpact).catch(() => {})
    getCarbonIndex(50).then(setCarbonIndex).catch(() => {})

    connectSocket(setLive)
    onUpdate(CHANNEL.news, (rows) => setNews((prev) => mergeNews(rows, prev)))
    onUpdate(CHANNEL.company, (rows) => setCompanies(rows))
    onUpdate(CHANNEL.macro, (rows) => setMacro(rows))
    onUpdate(CHANNEL.highImpact, (rows) => setHighImpact(rows))
    onUpdate(CHANNEL.projects, (rows) => setProjects(rows))
    onUpdate(CHANNEL.impact, (rows) => setImpact(rows))
    onUpdate(CHANNEL.carbonIndex, (rows) => setCarbonIndex(rows))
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
    } catch { /* ignore */ } finally { setLoadingMore(false) }
  }, [])

  const impactMap = React.useMemo(() => {
    const m = new Map()
    for (const i of impact) if (i.news_id) m.set(i.news_id, i)
    return m
  }, [impact])

  const value = {
    live, analytics, news, loadingMore, loadMore, companies, macro,
    highImpact, projects, impact, carbonIndex, impactMap,
  }
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}
