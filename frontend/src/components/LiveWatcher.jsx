import React, { useState, useRef } from 'react'
import { Eye, EyeOff, Play, Pause, Crosshair, AlertCircle, PlayCircle, RefreshCw, AppWindow } from 'lucide-react'

export default function LiveWatcher({ 
  frameData, 
  openWindows, 
  isWatcherRunning, 
  onToggleWatcher, 
  onSelectWindow, 
  selectedHwnd, 
  onRefreshWindows, 
  onRoiChange, 
  activeRoi 
}) {
  const [isSelectingRoi, setIsSelectingRoi] = useState(false)
  const [startPos, setStartPos] = useState(null)
  const [currentDragRoi, setCurrentDragRoi] = useState(null)
  const containerRef = useRef(null)

  const diffPct = frameData?.diff_pct || 0.0
  const recentEvents = frameData?.recent_events || []

  const handleMouseDown = (e) => {
    if (!isSelectingRoi || !containerRef.current || !isWatcherRunning) return
    const rect = containerRef.current.getBoundingClientRect()
    const x = e.clientX - rect.left
    const y = e.clientY - rect.top
    setStartPos({ x, y })
    setCurrentDragRoi({ left: x, top: y, width: 0, height: 0 })
  }

  const handleMouseMove = (e) => {
    if (!isSelectingRoi || !startPos || !containerRef.current) return
    const rect = containerRef.current.getBoundingClientRect()
    const curX = Math.max(0, Math.min(e.clientX - rect.left, rect.width))
    const curY = Math.max(0, Math.min(e.clientY - rect.top, rect.height))

    const left = Math.min(startPos.x, curX)
    const top = Math.min(startPos.y, curY)
    const width = Math.abs(curX - startPos.x)
    const height = Math.abs(curY - startPos.y)

    setCurrentDragRoi({ left, top, width, height })
  }

  const handleMouseUp = () => {
    if (!isSelectingRoi || !currentDragRoi || !containerRef.current) {
      setStartPos(null)
      return
    }

    const roiNorm = {
      left: Math.round(currentDragRoi.left),
      top: Math.round(currentDragRoi.top),
      width: Math.round(currentDragRoi.width),
      height: Math.round(currentDragRoi.height)
    }

    if (roiNorm.width > 20 && roiNorm.height > 20) {
      onRoiChange(roiNorm)
    }
    setStartPos(null)
    setCurrentDragRoi(null)
    setIsSelectingRoi(false)
  }

  const clearRoi = () => {
    onRoiChange(null)
  }

  return (
    <div className="glass-panel pane-col">
      {/* Pane Header */}
      <div className="pane-header">
        <div className="pane-title">
          <Eye size={16} />
          <span>The Eye (Window Watcher)</span>
        </div>

        {/* Start / Stop Toggle Button */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
          <button 
            className={`action-btn ${isWatcherRunning ? 'danger' : 'primary'}`}
            onClick={onToggleWatcher}
            style={{ padding: '5px 12px', fontSize: '12px', fontWeight: 600 }}
          >
            {isWatcherRunning ? (
              <>
                <Pause size={13} />
                <span>Stop Capture</span>
              </>
            ) : (
              <>
                <Play size={13} />
                <span>Start Capture</span>
              </>
            )}
          </button>
        </div>
      </div>

      {/* Window Selector Bar */}
      <div style={{ padding: '8px 14px', background: 'rgba(0,0,0,0.25)', borderBottom: '1px solid var(--border-subtle)', display: 'flex', alignItems: 'center', gap: '8px' }}>
        <AppWindow size={14} color="var(--accent-cyan)" />
        <span style={{ fontSize: '11px', fontWeight: 500, color: 'var(--text-secondary)' }}>Target:</span>
        <select 
          value={selectedHwnd || ''}
          onChange={(e) => {
            const val = e.target.value
            if (!val) {
              onSelectWindow(null, 'All Displays')
            } else {
              const hwnd = parseInt(val)
              const win = openWindows?.find(w => w.hwnd === hwnd)
              onSelectWindow(hwnd, win ? win.title : 'Selected Window')
            }
          }}
          style={{ 
            flex: 1,
            background: 'rgba(0,0,0,0.5)', 
            border: '1px solid var(--border-subtle)', 
            color: '#fff', 
            borderRadius: '4px',
            padding: '4px 8px',
            fontSize: '11px',
            fontFamily: 'var(--font-mono)',
            outline: 'none',
            maxWidth: '240px',
            textOverflow: 'ellipsis'
          }}
        >
          <option value="">🖥️ All Displays (Full Desktop)</option>
          {openWindows?.map(w => (
            <option key={w.hwnd} value={w.hwnd}>
              {w.is_unity ? '🎮 ' : (w.is_blender ? '🎨 ' : '🪟 ')}
              {w.title.length > 32 ? w.title.slice(0, 32) + '...' : w.title}
            </option>
          ))}
        </select>

        <button 
          className="action-btn"
          onClick={onRefreshWindows}
          title="Refresh Open Application Windows"
          style={{ padding: '4px 6px', fontSize: '11px' }}
        >
          <RefreshCw size={12} />
        </button>

        {/* ROI Controls */}
        <button 
          className={`action-btn ${isSelectingRoi ? 'primary' : ''}`}
          onClick={() => setIsSelectingRoi(!isSelectingRoi)}
          disabled={!isWatcherRunning}
          title="Click to draw a Directed ROI bounding box"
          style={{ padding: '4px 8px', fontSize: '11px' }}
        >
          <Crosshair size={12} />
          <span>{isSelectingRoi ? 'Selecting...' : 'ROI'}</span>
        </button>

        {activeRoi && (
          <button 
            className="action-btn"
            onClick={clearRoi}
            style={{ padding: '4px 6px', fontSize: '10px', color: 'var(--text-muted)' }}
          >
            Clear
          </button>
        )}
      </div>

      {/* Live Video / Canvas Box */}
      <div 
        className="watcher-feed-box" 
        ref={containerRef}
        onMouseDown={handleMouseDown}
        onMouseMove={handleMouseMove}
        onMouseUp={handleMouseUp}
        style={{ cursor: isSelectingRoi ? 'crosshair' : 'default', minHeight: '260px' }}
      >
        {isWatcherRunning && frameData?.image ? (
          <img 
            src={`data:image/jpeg;base64,${frameData.image}`} 
            alt="Application Window Stream" 
            className="watcher-img"
            draggable={false}
          />
        ) : (
          <div style={{ 
            display: 'flex', 
            flexDirection: 'column', 
            alignItems: 'center', 
            justifyContent: 'center', 
            gap: '12px',
            padding: '30px 20px',
            textAlign: 'center'
          }}>
            <div style={{ 
              width: '48px', 
              height: '48px', 
              borderRadius: '50%', 
              background: 'rgba(255,255,255,0.03)', 
              border: '1px solid var(--border-subtle)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              color: 'var(--text-muted)'
            }}>
              <EyeOff size={22} />
            </div>
            <div>
              <div style={{ fontSize: '13px', fontWeight: 600, color: 'var(--text-primary)' }}>
                Capture Paused (Zero CPU Mode)
              </div>
              <div style={{ fontSize: '11px', color: 'var(--text-muted)', marginTop: '4px', maxWidth: '280px' }}>
                Screen capture is stopped. Click below or select an application window to stream.
              </div>
            </div>
            <button 
              className="action-btn primary" 
              onClick={onToggleWatcher}
              style={{ marginTop: '6px', padding: '6px 14px', fontSize: '12px' }}
            >
              <Play size={13} />
              <span>Start Window Capture</span>
            </button>
          </div>
        )}

        {/* ROI Highlight Rectangle */}
        {isWatcherRunning && activeRoi && (
          <div 
            className="watcher-overlay-roi"
            style={{
              left: `${activeRoi.left}px`,
              top: `${activeRoi.top}px`,
              width: `${activeRoi.width}px`,
              height: `${activeRoi.height}px`
            }}
          />
        )}

        {/* Current Dragging ROI */}
        {isWatcherRunning && currentDragRoi && (
          <div 
            className="watcher-overlay-roi"
            style={{
              left: `${currentDragRoi.left}px`,
              top: `${currentDragRoi.top}px`,
              width: `${currentDragRoi.width}px`,
              height: `${currentDragRoi.height}px`,
              borderColor: 'var(--accent-emerald)'
            }}
          />
        )}

        {/* Badges Overlay */}
        {isWatcherRunning && (
          <div className="watcher-badges-overlay">
            <div className="overlay-tag">
              <span className="status-dot online pulsing" />
              <span>WINDOW LIVE (2 FPS)</span>
            </div>
            {frameData?.event?.type === 'CONSOLE_RED_ALERT' && (
              <div className="overlay-tag alert">
                <AlertCircle size={10} />
                <span>RED ALERT: CONSOLE ERROR</span>
              </div>
            )}
            {frameData?.event?.type === 'PLAY_MODE_TOGGLED' && (
              <div className="overlay-tag" style={{ color: 'var(--accent-cyan)' }}>
                <PlayCircle size={10} />
                <span>PLAY MODE ACTIVE</span>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Perceptual Activity Meter */}
      <div className="activity-meter">
        <span style={{ color: 'var(--text-muted)' }}>DIFF:</span>
        <div className="meter-track">
          <div 
            className={`meter-fill ${diffPct > 5.0 ? 'high' : ''}`}
            style={{ width: `${Math.min(100, diffPct * 10)}%` }}
          />
        </div>
        <span style={{ minWidth: '42px', textAlign: 'right', color: diffPct > 5.0 ? 'var(--accent-coral)' : 'var(--accent-cyan)' }}>
          {diffPct.toFixed(1)}%
        </span>
      </div>

      {/* Passive Visual Event Feed */}
      <div style={{ padding: '8px 12px 0 12px', display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
        <span style={{ fontSize: '11px', fontWeight: 600, color: 'var(--text-muted)', textTransform: 'uppercase' }}>
          Passive Visual Events ({recentEvents.length})
        </span>
      </div>

      <div className="event-feed-list">
        {recentEvents.length === 0 ? (
          <div style={{ textAlign: 'center', color: 'var(--text-muted)', fontSize: '12px', padding: '20px 0' }}>
            {isWatcherRunning 
              ? 'Monitoring application window for scene shifts...' 
              : 'Capture paused. Start capture to detect scene changes.'}
          </div>
        ) : (
          recentEvents.map(evt => (
            <div key={evt.id} className={`event-card ${evt.type === 'CONSOLE_RED_ALERT' ? 'alert' : ''}`}>
              {evt.thumbnail_b64 && (
                <img 
                  src={`data:image/jpeg;base64,${evt.thumbnail_b64}`} 
                  alt="Event Crop" 
                  className="event-thumb" 
                />
              )}
              <div className="event-details">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <span className="event-type-badge">{evt.type}</span>
                  <span style={{ fontSize: '10px', color: 'var(--text-muted)', fontFamily: 'var(--font-mono)' }}>
                    {evt.timestamp}
                  </span>
                </div>
                <div className="event-desc">{evt.description}</div>
              </div>
            </div>
          ))
        )}
      </div>
    </div>
  )
}
