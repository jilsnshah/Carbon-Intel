import React from 'react'
import { Link, useParams } from 'react-router-dom'
import { ArrowLeft } from 'lucide-react'
import { getProjectDetails } from '../services/api.js'
import { f } from '../lib.jsx'
import { AskTab, ReportTab, KV } from './CompanyDetail.jsx'

export default function ProjectDetail() {
  const { id } = useParams()
  const [ov, setOv] = React.useState(null)
  const [tab, setTab] = React.useState('overview')
  React.useEffect(() => { getProjectDetails(id).then((r) => setOv(r?.data || {})).catch(() => setOv({})) }, [id])
  const traded = ov?.best_price > 0

  return (
    <div className="page">
      <div className="breadcrumb"><Link to="/projects"><ArrowLeft size={13} style={{ verticalAlign: '-2px' }} /> Carbon Projects</Link> / {id}</div>
      <div className="detail-hero">
        <div>
          <div className="big">{ov?.name || id}</div>
          <div className="muted">{ov?.category} · {ov?.country}{ov?.region ? ` (${ov.region})` : ''}</div>
        </div>
        <div style={{ marginLeft: 'auto', textAlign: 'right' }}>
          <div style={{ fontSize: 24, fontWeight: 800 }} className={traded ? 'up' : 'muted'}>
            {traded ? '$' + f(ov.best_price, 2) : '—'}
          </div>
          <div className="muted">{traded ? `${ov.listing_count} listings · $/tCO₂e` : 'registry only'}</div>
        </div>
      </div>

      <div className="tabs">
        {[['overview', 'Overview'], ['report', 'AI Report'], ['ask', 'Ask']].map(([k, l]) => (
          <div key={k} className={`tab ${tab === k ? 'on' : ''}`} onClick={() => setTab(k)}>{l}</div>
        ))}
      </div>

      {tab === 'overview' && (!ov ? <div className="working"><span className="spin" /> loading…</div> : (
        <div style={{ maxWidth: 620 }}>
          <KV rows={[
            ['Project ID', ov.project_id || id], ['Name', ov.name], ['Category', ov.category],
            ['Country', ov.country], ['Region', ov.region], ['Proponent', ov.proponent],
            ['Methodology', ov.methodology],
            ['Est. Annual Reductions', ov.est_annual_reductions ? ov.est_annual_reductions.toLocaleString() + ' tCO₂e/yr' : null],
            ['Spot Price (best ask)', traded ? '$' + f(ov.best_price, 2) + '/tCO₂e' : 'not traded (registry only)'],
            ['Avg Price', traded && ov.avg_price > 0 ? '$' + f(ov.avg_price, 2) + '/tCO₂e' : null],
            ['Supply', traded && (ov.total_supply || ov.supply) > 0 ? (ov.total_supply || ov.supply).toLocaleString() + ' credits' : null],
            ['Vintage', traded && ov.vintage && ov.vintage !== 'N/A' ? ov.vintage : null],
            ['Listings', traded ? ov.listing_count : null],
            ['Registry Status', ov.registry_status],
            ['Verra Registry', (ov.buy_link || ov.registry_url) ? <a href={ov.buy_link || ov.registry_url} target="_blank" rel="noreferrer">View on Verra ↗</a> : null],
          ]} />
          <button className="btn primary" style={{ marginTop: 16 }} onClick={() => setTab('report')}>Generate AI report →</button>
        </div>
      ))}
      {tab === 'report' && <ReportTab type="project" id={id} kind="report" />}
      {tab === 'ask' && <AskTab type="project" id={id} />}
    </div>
  )
}
