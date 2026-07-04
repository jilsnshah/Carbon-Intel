import React from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter, Routes, Route } from 'react-router-dom'
import App from './App.jsx'
import { DataProvider } from './DataContext.jsx'
import Dashboard from './pages/Dashboard.jsx'
import IndexPage from './pages/IndexPage.jsx'
import Projects from './pages/Projects.jsx'
import Companies from './pages/Companies.jsx'
import NewsPage from './pages/NewsPage.jsx'
import MacroPage from './pages/MacroPage.jsx'
import MacroDetail from './pages/MacroDetail.jsx'
import CompanyDetail from './pages/CompanyDetail.jsx'
import ProjectDetail from './pages/ProjectDetail.jsx'
import './index.css'

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <DataProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/" element={<App />}>
            <Route index element={<Dashboard />} />
            <Route path="index" element={<IndexPage />} />
            <Route path="projects" element={<Projects />} />
            <Route path="companies" element={<Companies />} />
            <Route path="news" element={<NewsPage />} />
            <Route path="macro" element={<MacroPage />} />
            <Route path="macro/:theme" element={<MacroDetail />} />
            <Route path="company/:ticker" element={<CompanyDetail />} />
            <Route path="project/:id" element={<ProjectDetail />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </DataProvider>
  </React.StrictMode>,
)
