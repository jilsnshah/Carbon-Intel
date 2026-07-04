import React from 'react'
import { useNavigate } from 'react-router-dom'
import { ChevronRight, Search } from 'lucide-react'
import { useData } from '../DataContext.jsx'
import { Card } from '../components/ui.jsx'
import { f, humanNum } from '../lib.jsx'

export default function Projects() {
  const { projects } = useData()
  const nav = useNavigate()
  const [q, setQ] = React.useState('')
  const [cat, setCat] = React.useState('')
  const [only, setOnly] = React.useState('all') // all | traded

  const categories = [...new Set(projects.map((p) => p.category).filter(Boolean))].sort()
  const rows = projects
    .filter((p) => (only === 'all' || p.best_price > 0))
    .filter((p) => !cat || p.category === cat)
    .filter((p) => !q || (p.project_name || '').toLowerCase().includes(q.toLowerCase()) || (p.project_id || '').toLowerCase().includes(q.toLowerCase()))
    .sort((a, b) => (b.best_price > 0) - (a.best_price > 0) || (b.listing_count || 0) - (a.listing_count || 0))
  const shown = rows.slice(0, 1000)

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Carbon Projects</h1>
          <div className="sub">{projects.length.toLocaleString()} Verra VCS projects · {projects.filter((p) => p.best_price > 0).length} traded on Carbonmark — click any for its AI report</div>
        </div>
      </div>
      <div className="filters">
        <div style={{ position: 'relative', flex: 1, maxWidth: 300 }}>
          <Search size={15} style={{ position: 'absolute', left: 11, top: 10, color: 'var(--muted)' }} />
          <input className="input" style={{ paddingLeft: 32 }} placeholder="Search name or VCS ID…" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <select className="input" value={cat} onChange={(e) => setCat(e.target.value)}>
          <option value="">All categories</option>
          {categories.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
        <select className="input" value={only} onChange={(e) => setOnly(e.target.value)}>
          <option value="all">All projects</option>
          <option value="traded">Traded only</option>
        </select>
      </div>
      <Card>
        <div className="tbl-wrap">
          <table>
            <thead><tr>
              <th className="l">Project</th><th className="l">Category</th><th className="l">Country</th>
              <th>Spot $/t</th><th>Avg $/t</th><th>Supply</th><th>Vintage</th><th>Listings</th><th className="l">Status</th><th></th>
            </tr></thead>
            <tbody>
              {shown.map((p) => {
                const traded = p.best_price > 0
                return (
                  <tr key={p.project_id} className="clik" onClick={() => nav(`/project/${p.project_id}`)}>
                    <td className="l" style={{ maxWidth: 300, overflow: 'hidden', textOverflow: 'ellipsis' }}>
                      <span className="sym" style={{ fontSize: 12, color: 'var(--muted)' }}>{p.project_id}</span>&nbsp; {p.project_name}
                    </td>
                    <td className="l"><span className="badge violet">{p.category}</span></td>
                    <td className="l muted">{p.country}</td>
                    <td className={traded ? 'up' : 'muted'}>{traded ? '$' + f(p.best_price, 2) : '—'}</td>
                    <td className="muted">{traded && p.avg_price > 0 ? '$' + f(p.avg_price, 2) : '—'}</td>
                    <td className="muted">{traded && p.supply > 0 ? humanNum(p.supply) : '—'}</td>
                    <td className="muted">{traded && p.vintage ? p.vintage : '—'}</td>
                    <td className="muted">{traded ? p.listing_count : '—'}</td>
                    <td className="l">{traded ? <span className="badge green">Traded</span> : <span className="badge gray">Registry</span>}</td>
                    <td><ChevronRight size={15} className="chev" /></td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </Card>
      <p className="muted" style={{ fontSize: 12.5, marginTop: 10 }}>
        Showing {shown.length.toLocaleString()} of {rows.length.toLocaleString()} matching projects{rows.length > shown.length ? ' — refine with search or filters to narrow down' : ''}.
      </p>
    </div>
  )
}
