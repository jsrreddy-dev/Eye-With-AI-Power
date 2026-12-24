import { Plug, Settings } from 'lucide-react'

function EngineChip({ name, state, onClick }) {
  return (
    <button className={`chip chip-${state.kind}`} onClick={onClick} title={state.title}>
      <span className={`dot ${state.kind === 'ok' ? 'ok' : state.kind === 'warn' ? 'warn' : ''}`} />
      <span className="chip-name">{name}</span>
      <span className="chip-detail">{state.text}</span>
    </button>
  )
}

function unityState(u) {
  if (!u) return { kind: 'off', text: 'checking…' }
  if (u.connected) {
    const info = u.project_info || {}
    return { kind: u.bridge_outdated ? 'warn' : 'ok', text: `${info.projectName} (${info.unityVersion})`,
      title: u.bridge_outdated ? 'The bridge in this project is out of date. Open setup to update it.' : u.status_message }
  }
  const d = u.detection || {}
  return { kind: 'off', title: 'Open setup to connect Unity',
    text: !d.is_unity_editor_running ? 'not open' : d.open_project_has_bridge ? 'loading or compiling…' : 'bridge not installed' }
}

function blenderState(b) {
  if (!b) return { kind: 'off', text: 'checking…' }
  if (b.connected) {
    return { kind: b.addon_outdated ? 'warn' : 'ok', text: b.blender_info?.blender_version,
      title: b.addon_outdated ? 'The add-on is out of date. Open setup to update it.' : b.status_message }
  }
  return { kind: 'off', text: b.detection?.is_blender_running ? 'add-on not loaded' : 'not open', title: 'Open setup to connect Blender' }
}

export default function TopBar({ health, offline, onSetup, onSettings, view, setView }) {
  return (
    <header className="topbar">
      <div className="brand">
        <svg viewBox="0 0 32 32" width="22" height="22" aria-hidden>
          <path d="M2 16c4-7 9-10 14-10s10 3 14 10c-4 7-9 10-14 10S6 23 2 16z" fill="none" stroke="currentColor" strokeWidth="2" />
          <circle cx="16" cy="16" r="4.5" fill="var(--z)" />
        </svg>
        <span>Eye With AI Power</span>
      </div>
      <nav className="engines" aria-label="Connected apps">
        <EngineChip name="Unity" state={unityState(health?.unity)} onClick={onSetup} />
        <EngineChip name="Blender" state={blenderState(health?.blender)} onClick={onSetup} />
        {offline && <span className="chip chip-warn"><span className="dot warn" /> App backend not reachable</span>}
      </nav>
      <div className="view-switch" role="tablist" aria-label="Right panel">
        <button role="tab" aria-selected={view === 'eye'} className={view === 'eye' ? 'active' : ''} onClick={() => setView('eye')}>Live view</button>
        <button role="tab" aria-selected={view === 'report'} className={view === 'report' ? 'active' : ''} onClick={() => setView('report')}>Report</button>
      </div>
      <button className="icon" onClick={onSetup} aria-label="Set up apps" title="Set up apps"><Plug size={17} /></button>
      <button className="icon" onClick={onSettings} aria-label="Settings" title="Settings"><Settings size={17} /></button>
    </header>
  )
}
