import React from 'react'
import { useData } from '../DataContext.jsx'
import { Card, KPI, Empty } from '../components/ui.jsx'
import { f, humanNum } from '../lib.jsx'

export default function IndexPage() {
  const { carbonIndex, projects } = useData()
  const idx = [...carbonIndex].sort((a, b) => (b.market_value || 0) - (a.market_value || 0))
  const floor = carbonIndex.reduce((m, c) => (c.floor_price > 0 ? Math.min(m, c.floor_price) : m), Infinity)
  const totalMkt = carbonIndex.reduce((s, c) => s + (c.market_value || 0), 0)
  const traded = projects.filter((p) => p.best_price > 0).length

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Carbon Credit Index</h1>
          <div className="sub">VCM benchmark by category — Verra registry metadata ⨝ live Carbonmark marketplace prices</div>
        </div>
      </div>

      <div className="grid kpis" style={{ marginBottom: 16 }}>
        <KPI k="Market Floor" v={floor === Infinity ? '—' : '$' + f(floor, 2)} s="cheapest best-ask $/tCO₂e" tone="up" />
        <KPI k="Total Market Value" v={'$' + humanNum(totalMkt)} s="Σ best-ask · supply" />
        <KPI k="Traded Projects" v={traded} s="live Carbonmark listings" />
        <KPI k="Categories" v={carbonIndex.length} s="index constituents" />
      </div>

      <Card title="Index constituents">
        <div className="tbl-wrap">
          <table>
            <thead><tr>
              <th className="l">Category</th><th>Floor $/t</th><th>Avg $/t</th><th>Max $/t</th>
              <th>Supply</th><th>Market Value</th><th>Projects</th><th>Listings</th>
            </tr></thead>
            <tbody>
              {idx.length === 0 && <tr><td colSpan={8}><Empty>awaiting Carbonmark join…</Empty></td></tr>}
              {idx.map((c) => (
                <tr key={c.category}>
                  <td className="l sym">{c.category}</td>
                  <td className="up">${f(c.floor_price, 2)}</td>
                  <td>${f(c.avg_price, 2)}</td>
                  <td>${f(c.max_price, 2)}</td>
                  <td className="muted">{humanNum(c.total_supply)}</td>
                  <td className="up">${humanNum(c.market_value)}</td>
                  <td>{c.project_count}</td>
                  <td className="muted">{c.total_listings}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
      <p className="muted" style={{ fontSize: 12.5, marginTop: 12 }}>
        Prices are real per-tonne best-asks aggregated from Carbonmark marketplace listings. Registry metadata (category,
        country, methodology, status) comes from the live Verra VCS registry. Only projects actively listed on Carbonmark
        contribute a price; the rest are registry-only.
      </p>
    </div>
  )
}
