import React from 'react'
import { Sparkles, X, Send } from 'lucide-react'
import { sendChat } from '../services/api.js'

export default function Assistant() {
  const [open, setOpen] = React.useState(false)
  const [msgs, setMsgs] = React.useState([
    { role: 'bot', html: 'Hi — I\'m your carbon market assistant. Ask about the credit index, spot prices, projects, companies, or news.' },
  ])
  const [input, setInput] = React.useState('')
  const [busy, setBusy] = React.useState(false)
  const bodyRef = React.useRef(null)
  React.useEffect(() => { if (bodyRef.current) bodyRef.current.scrollTop = bodyRef.current.scrollHeight }, [msgs, open, busy])

  const send = async () => {
    const q = input.trim()
    if (!q || busy) return
    setInput(''); setMsgs((m) => [...m, { role: 'user', html: q }]); setBusy(true)
    try { const html = await sendChat(q); setMsgs((m) => [...m, { role: 'bot', html }]) }
    catch { setMsgs((m) => [...m, { role: 'bot', html: 'Error reaching AI service.' }]) }
    setBusy(false)
  }

  if (!open) return <button className="ai-fab" onClick={() => setOpen(true)}><Sparkles size={17} /> Ask AI</button>
  return (
    <div className="ai-panel">
      <div className="ai-head"><span><Sparkles size={15} style={{ verticalAlign: '-2px', color: 'var(--brand)' }} /> Assistant</span>
        <X size={18} className="x" onClick={() => setOpen(false)} /></div>
      <div className="ai-body" ref={bodyRef}>
        {msgs.map((m, i) => (
          <div key={i} className={`ai-msg ${m.role}`}><div className="ai-bubble" dangerouslySetInnerHTML={{ __html: m.html }} /></div>
        ))}
        {busy && <div className="ai-msg bot"><div className="ai-bubble ai-typing">thinking…</div></div>}
      </div>
      <div className="ai-input">
        <input className="input" value={input} onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); send() } }} placeholder="Ask anything…" />
        <button type="button" className="btn primary" onClick={send} disabled={busy}><Send size={15} /></button>
      </div>
    </div>
  )
}
