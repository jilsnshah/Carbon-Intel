import React from 'react'
import { NavLink } from 'react-router-dom'
import { Leaf, Moon, Sun } from 'lucide-react'
import { useData } from '../DataContext.jsx'

export default function Nav() {
  const { live } = useData()
  const [theme, setTheme] = React.useState(() => localStorage.getItem('theme') || 'light')
  React.useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme)
    localStorage.setItem('theme', theme)
  }, [theme])

  return (
    <nav className="nav">
      <div className="nav-in">
        <NavLink to="/" className="brand">
          <span className="logo"><Leaf size={16} /></span>
          Carbon<span style={{ color: 'var(--muted)', fontWeight: 700 }}>Intel</span>
        </NavLink>
        <div className="nav-links">
          <NavLink to="/" end>Dashboard</NavLink>
          <NavLink to="/index">Credit Index</NavLink>
          <NavLink to="/projects">Carbon Projects</NavLink>
          <NavLink to="/companies">Companies</NavLink>
          <NavLink to="/macro">Macro</NavLink>
          <NavLink to="/news">News</NavLink>
        </div>
        <div className="nav-right">
          <span className={`live-dot ${live ? 'on' : ''}`}><span className="d" />{live ? 'Live' : 'Offline'}</span>
          <button className="icon-btn" onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')} title="Toggle theme">
            {theme === 'dark' ? <Sun size={16} /> : <Moon size={16} />}
          </button>
        </div>
      </div>
    </nav>
  )
}
