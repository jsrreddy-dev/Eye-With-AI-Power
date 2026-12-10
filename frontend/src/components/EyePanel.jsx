import { useEffect, useRef, useState } from 'react'
import { Crosshair, Pause, Play, RefreshCw, Wrench, X } from 'lucide-react'
import { api, useSocket } from '../api'
import { fixGoal } from './Conversation'

const EVENT_LABEL = { CONSOLE_ERROR: 'Console error', PLAY_MODE: 'Play mode', VISUAL_CHANGE: 'View changed' }

export default function EyePanel({ onImage, onAsk, busy }) {
  const [status, setStatus] = useState({ is_running: false, target_hwnd: null, target_title: 'Primary display', roi: null })
  const [frame, setFrame] = useState(null)
  const [error, setError] = useState(null)
  const [events, setEvents] = useState([])
  const [windows, setWindows] = useState([])
  const [drawing, setDrawing] = useState(false)
  const [drag, setDrag] = useState(null)
  const imgRef = useRef(null)

  const [connected, send] = useSocket('/ws/watcher', (m) => {
    if (m.type === 'STATUS') {
      setStatus(m)
      if (m.recent_events) setEvents(m.recent_events)
      if (!m.is_running) setError(m.last_error || null)
    } else if (m.type === 'FRAME') {
      setFrame(m)
      setError(null)
      if (m.event) setEvents((ev) => [m.event, ...ev].slice(0, 50))
    } else if (m.type === 'EVENT') {
      setEvents((ev) => [m.event, ...ev].slice(0, 50))
    } else if (m.type === 'ERROR') {
      setError(m.message)
    }
  })

  const refreshWindows = () => api('/api/watcher/windows').then(setWindows).catch(() => {})
  useEffect(() => { refreshWindows() }, [])

  const pick = (value) => {
    const win = windows.find((w) => String(w.hwnd) === value)
    setFrame(null)
    send({ target_hwnd: win ? win.hwnd : null, target_title: win ? win.title : null, action: 'start' })
  }

  // Region drawing: display pixels -> the window's own pixels (what the backend crops in).
  const toSource = (clientX, clientY) => {
    const rect = imgRef.current.getBoundingClientRect()
    const x = Math.min(Math.max(clientX - rect.left, 0), rect.width)
    const y = Math.min(Math.max(clientY - rect.top, 0), rect.height)
    const base = status.roi || { left: 0, top: 0, width: frame.source_width, height: frame.source_height }
    return { x: base.left + (x * base.width) / rect.width, y: base.top + (y * base.height) / rect.height, dx: x, dy: y }
  }
  const onDown = (e) => {
    if (!drawing || !frame) return
    const p = toSource(e.clientX, e.clientY)
    setDrag({ start: p, end: p })
  }
  const onMove = (e) => { if (drag) setDrag({ ...drag, end: toSource(e.clientX, e.clientY) }) }
  const onUp = () => {
    if (!drag) return
    const { start, end } = drag
    const roi = { left: Math.round(Math.min(start.x, end.x)), top: Math.round(Math.min(start.y, end.y)),
      width: Math.round(Math.abs(end.x - start.x)), height: Math.round(Math.abs(end.y - start.y)) }
    setDrag(null)
    setDrawing(false)
    if (roi.width >= 8 && roi.height >= 8) send({ roi })
  }

  const selected = status.target_hwnd ? String(status.target_hwnd) : ''
  const knownSelected = !selected || windows.some((w) => String(w.hwnd) === selected)

  return (
    <section className="eye" aria-label="Live view">
      <div className="eye-bar">
        <select value={selected} onChange={(e) => pick(e.target.value)} onFocus={refreshWindows} aria-label="Window to watch">
          <option value="">Whole primary display</option>
          {!knownSelected && <option value={selected}>{status.target_title}</option>}
          {windows.map((w) => (
            <option key={w.hwnd} value={w.hwnd}>{w.minimized ? '(minimized) ' : ''}{w.title}</option>
          ))}
        </select>
        <button className="icon" onClick={refreshWindows} aria-label="Refresh window list" title="Refresh window list"><RefreshCw size={15} /></button>
        <button
          className={status.is_running ? 'watching' : 'primary'}
          onClick={() => send({ action: status.is_running ? 'stop' : 'start' })}
          disabled={!connected}
        >
          {status.is_running ? <><Pause size={15} /> Pause</> : <><Play size={15} /> Watch</>}
        </button>
      </div>

      <div className={`viewport ${status.is_running ? 'live' : ''} ${drawing ? 'drawing' : ''}`}
        onMouseDown={onDown} onMouseMove={onMove} onMouseUp={onUp} onMouseLeave={onUp}>
        {frame ? (
          <>
            <img ref={imgRef} src={`data:image/jpeg;base64,${frame.image}`} alt={`Live view of ${status.target_title}`} draggable={false} />
            {drag && imgRef.current && (() => {
              const a = drag.start, b = drag.end
              return <div className="roi-box" style={{ left: Math.min(a.dx, b.dx) + imgRef.current.offsetLeft, top: Math.min(a.dy, b.dy) + imgRef.current.offsetTop,
                width: Math.abs(b.dx - a.dx), height: Math.abs(b.dy - a.dy) }} />
            })()}
          </>
        ) : (
          <p className="viewport-empty">{error || (status.is_running ? 'Waiting for the first frame…' : 'Pick a window and press Watch. The agent can also look at any window on its own.')}</p>
        )}
        {frame && error && <p className="viewport-error">{error}</p>}
        {frame && !status.is_running && <span className="viewport-badge">Paused</span>}
      </div>

      <div className="eye-tools">
        {frame && (status.roi
          ? <button className="quiet" onClick={() => send({ roi: null })}><X size={14} /> Show the whole window</button>
          : <button className={`quiet ${drawing ? 'active' : ''}`} onClick={() => setDrawing(!drawing)} aria-pressed={drawing}>
              <Crosshair size={14} /> {drawing ? 'Drag over the area to focus on' : 'Focus on an area'}
            </button>)}
        {frame && <span className="muted">{frame.source_width}×{frame.source_height}{status.roi ? `, area ${status.roi.width}×${status.roi.height}` : ''}</span>}
      </div>

      <div className="events">
        <h3>What happened</h3>
        {events.length === 0
          ? <p className="muted">Unity console errors, play mode changes and big visual changes show up here while you watch.</p>
          : (
            <ul>
              {events.map((ev) => (
                <li key={ev.id} className={`ev ev-${ev.type.toLowerCase()}`}>
                  <time>{ev.timestamp}</time>
                  <span className="ev-type">{EVENT_LABEL[ev.type] || ev.type}</span>
                  <span className="ev-desc">{ev.description}</span>
                  {ev.type === 'CONSOLE_ERROR' && onAsk && (
                    <button className="quiet ev-fix" disabled={busy} onClick={() => onAsk(fixGoal([{ message: ev.description }]))}
                      title="Ask the agent to fix this error"><Wrench size={13} /> Fix</button>
                  )}
                  {ev.thumbnail_b64 && (
                    <button className="ev-thumb" onClick={() => onImage({ mime: 'image/jpeg', data: ev.thumbnail_b64 })} aria-label="Show snapshot">
                      <img src={`data:image/jpeg;base64,${ev.thumbnail_b64}`} alt="" />
                    </button>
                  )}
                </li>
              ))}
            </ul>
          )}
      </div>
    </section>
  )
}
