import React from 'react'
import { useData } from '../DataContext.jsx'
import { Card, NewsList } from '../components/ui.jsx'

export default function NewsPage() {
  const { news, impactMap, loadMore, loadingMore } = useData()
  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Live News</h1>
          <div className="sub">Carbon & climate headlines with sentiment, price reaction, and publication→capture latency (⚡)</div>
        </div>
      </div>
      <Card>
        <NewsList items={news} impactMap={impactMap} onLoadMore={loadMore} loadingMore={loadingMore} />
      </Card>
    </div>
  )
}
