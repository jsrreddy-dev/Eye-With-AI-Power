import React from 'react'
import { Eye, EyeOff, Cpu, Wrench, Settings, Play, Pause, CheckCircle2, AlertTriangle, RefreshCw } from 'lucide-react'

export default function Header({ 
  health, 
  activeProvider, 
  isWatcherRunning,
  onToggleWatcher,
  onOpenWizard, 
  onOpenSettings, 
  onRefreshHealth,
  isRefreshing 
}) {
  const unityConnected = health?.unity?.connected
  const blenderConnected = health?.blender?.connected
  const unityHasInstall = health?.unity?.detection?.has_unity_6_installed

  return (
    <header className="top-header">
      <div className="brand-section">
        <div className="brand-logo">
          <Eye size={20} />
        </div>
        <div>
          <div className="brand-title">EYE WITH AI POWER</div>
          <div className="brand-subtitle">UNITY 6 & BLENDER ORCHESTRATOR</div>
        </div>
      </div>

      <div className="header-status-group">
        {/* Watcher Capture Toggle Badge */}
        <div 
          className="status-badge"
          onClick={onToggleWatcher}
          style={{ 
            cursor: 'pointer', 
            borderColor: isWatcherRunning ? 'var(--accent-cyan)' : 'var(--border-subtle)',
            background: isWatcherRunning ? 'rgba(0,240,255,0.06)' : 'rgba(255,255,255,0.02)'
          }}
          title={isWatcherRunning ? 'Click to pause capture' : 'Click to start capture'}
        >
          {isWatcherRunning ? (
            <>
              <div className="status-dot online pulsing" />
              <span style={{ color: 'var(--accent-cyan)' }}>Eye: Capturing</span>
            </>
          ) : (
            <>
              <div className="status-dot offline" />
              <span style={{ color: 'var(--text-muted)' }}>Eye: Paused (Start)</span>
            </>
          )}
        </div>

        {/* Unity Bridge Status */}
        <div 
          className="status-badge" 
          title={health?.unity?.status_message || "Unity MCP Bridge"}
          onClick={onOpenWizard}
          style={{ cursor: 'pointer' }}
        >
          <div className={`status-dot ${unityConnected ? 'online pulsing' : 'offline'}`} />
          <span>Unity 6: {unityConnected ? `Connected (${health?.unity?.active_port})` : (unityHasInstall ? 'Ready to Connect' : 'Disconnected')}</span>
        </div>

        {/* Blender Bridge Status */}
        <div 
          className="status-badge" 
          title={health?.blender?.status_message || "Blender Bridge"}
          onClick={onOpenWizard}
          style={{ cursor: 'pointer' }}
        >
          <div className={`status-dot ${blenderConnected ? 'online' : 'offline'}`} />
          <span>Blender: {blenderConnected ? 'Connected (9876)' : 'Disconnected'}</span>
        </div>

        {/* Active AI Provider */}
        <div 
          className="status-badge"
          onClick={onOpenSettings}
          style={{ cursor: 'pointer', borderColor: 'var(--border-glow)' }}
        >
          <Cpu size={14} color="var(--accent-cyan)" />
          <span style={{ color: 'var(--accent-cyan)' }}>AI: {activeProvider?.toUpperCase() || 'GEMINI'}</span>
        </div>

        {/* Refresh Diagnostics */}
        <button 
          className="action-btn" 
          onClick={onRefreshHealth} 
          title="Refresh Engine Diagnostics"
          disabled={isRefreshing}
        >
          <RefreshCw size={14} className={isRefreshing ? 'animate-spin' : ''} />
        </button>

        {/* Setup Wizard Button */}
        <button className="action-btn primary" onClick={onOpenWizard}>
          <Wrench size={14} />
          <span>Setup Wizard</span>
        </button>

        {/* Settings Button */}
        <button className="action-btn" onClick={onOpenSettings}>
          <Settings size={14} />
        </button>
      </div>
    </header>
  )
}
