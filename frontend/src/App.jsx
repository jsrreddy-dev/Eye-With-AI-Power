import { useCallback, useEffect, useState } from 'react'
import { api } from './api'
import { useAgent } from './useAgent'
import TopBar from './components/TopBar'
import Conversation from './components/Conversation'
import EyePanel from './components/EyePanel'
import ReportPanel from './components/ReportPanel'
import Dialog from './components/Dialog'
import SetupPanel from './components/SetupPanel'
import SettingsPanel from './components/SettingsPanel'

const SETUP_SEEN = 'eye.setupSeen'

const fixGoal = (errors) => 'Fix these Unity console errors:\n' +
  errors.slice(0, 5).map((e) => `- ${(e.message || String(e)).split('\n')[0]}`).join('\n')

export default function App() {
  const agent = useAgent()
  const [health, setHealth] = useState(null)
  const [offline, setOffline] = useState(false)
  const [settings, setSettings] = useState(null)
  const [dialog, setDialog] = useState(null) // 'setup' | 'settings' | null
  const [view, setView] = useState('eye')
  const [image, setImage] = useState(null)
  const [fixing, setFixing] = useState(null) // errors waiting for the "may it write code?" answer

  const loadHealth = useCallback(() => api('/api/health')
    .then((h) => { setHealth(h); setOffline(false); return h })
    .catch(() => setOffline(true)), [])
  const loadSettings = useCallback(() => api('/api/settings').then(setSettings).catch(() => {}), [])

  useEffect(() => {
    loadSettings()
    loadHealth().then((h) => {
      // First launch with nothing connected: open setup once.
      if (h && !h.unity.connected && !h.blender.connected && !localStorage.getItem(SETUP_SEEN)) {
        localStorage.setItem(SETUP_SEEN, '1')
        setDialog('setup')
      }
    })
    const timer = setInterval(() => { if (!document.hidden) loadHealth() }, 5000)
    return () => clearInterval(timer)
  }, [loadHealth, loadSettings])

  // After a run, show the report tab's data fresh and re-check engines.
  const last = agent.runs[agent.runs.length - 1]
  const finished = last && !['running', 'starting'].includes(last.status) ? last.id : null
  useEffect(() => { if (finished) loadHealth() }, [finished, loadHealth])

  // A run that ends while the window is in the background marks the title until you come back.
  useEffect(() => {
    if (!finished || !document.hidden) return
    const ok = last.status === 'completed' && !last.result?.failed_calls
    document.title = `${ok ? '(Done)' : '(Needs a look)'} Eye With AI Power`
    const reset = () => { if (!document.hidden) document.title = 'Eye With AI Power' }
    document.addEventListener('visibilitychange', reset)
    return () => document.removeEventListener('visibilitychange', reset)
  }, [finished]) // eslint-disable-line react-hooks/exhaustive-deps

  // Esc stops a running request (unless a dialog is open: there Esc closes the dialog).
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape' && agent.running && !dialog && !image && !fixing) agent.stop() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [agent, dialog, image, fixing])

  const settingsChanged = () => { loadSettings(); loadHealth() }

  // Fixing console errors nearly always means changing a script, which is off by default: ask first.
  const fixErrors = (errors) => (settings?.agent.allow_code_execution ? agent.start(fixGoal(errors)) : setFixing(errors))
  const answerFix = async (allow) => {
    const errors = fixing
    setFixing(null)
    if (allow) {
      await api('/api/settings/agent', { method: 'POST', body: { allow_code_execution: true } })
      loadSettings()
    }
    agent.start(fixGoal(errors))
  }

  return (
    <div className="app">
      <TopBar health={health} offline={offline} onSetup={() => setDialog('setup')} onSettings={() => setDialog('settings')}
        view={view} setView={setView} />
      <main className="workspace">
        <Conversation agent={agent} health={health} onImage={setImage} onFix={fixErrors}
          onOpenSetup={() => setDialog('setup')} onOpenSettings={() => setDialog('settings')} />
        <div className="side">
          <div hidden={view !== 'eye'} className="side-pane"><EyePanel onImage={setImage} onFix={fixErrors} busy={agent.running} /></div>
          {view === 'report' && <div className="side-pane"><ReportPanel refreshKey={finished} /></div>}
        </div>
      </main>

      <Dialog open={dialog === 'setup'} title="Connect your apps" wide onClose={() => { setDialog(null); settingsChanged() }}>
        <SetupPanel health={health} settings={settings} onSettingsChanged={settingsChanged} />
      </Dialog>
      <Dialog open={dialog === 'settings'} title="Settings" wide onClose={() => setDialog(null)}>
        <SettingsPanel settings={settings} onSettingsChanged={settingsChanged} running={agent.running}
          onClearConversation={async () => { await agent.clear(); setDialog(null) }} />
      </Dialog>
      <Dialog open={!!fixing} title="Let the agent write code?" onClose={() => setFixing(null)}>
        <p>Fixing this error probably means changing a C# script, and that's turned off right now.</p>
        <p className="muted">If you allow it, the agent can change scripts in your Unity project and run Python in Blender until
          you turn it off in Settings. It saves a copy of a script before changing it.</p>
        <div className="row">
          <button className="primary" onClick={() => answerFix(true)}>Allow and fix</button>
          <button onClick={() => answerFix(false)}>Only explain the fix</button>
        </div>
      </Dialog>
      <Dialog open={!!image} title="Screenshot" wide onClose={() => setImage(null)}>
        {image && <img className="lightbox" src={`data:${image.mime};base64,${image.data}`} alt="Screenshot from the agent" />}
      </Dialog>
    </div>
  )
}
