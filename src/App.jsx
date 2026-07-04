import React from 'react'
import { Outlet } from 'react-router-dom'
import Nav from './components/Nav.jsx'
import Assistant from './components/Assistant.jsx'
import { useData } from './DataContext.jsx'
import { f, pct, dir } from './lib.jsx'

function Tape() {
  const { companies } = useData()
  const items = companies.filter((c) => c.ticker)
  if (!items.length) return null
  const one = items.map((c) => (
    <span className="t" key={c.ticker}>
      <span className="sym">{c.ticker}</span>{' '}
      <span className="mono">{f(c.stock_price, 2)}</span>{' '}
      <span className={dir(c.change_percent)}>{pct(c.change_percent)}</span>
    </span>
  ))
  return <div className="tape"><div className="track">{one}{one}</div></div>
}

export default function App() {
  return (
    <div className="app">
      <Nav />
      <Tape />
      <Outlet />
      <Assistant />
    </div>
  )
}
