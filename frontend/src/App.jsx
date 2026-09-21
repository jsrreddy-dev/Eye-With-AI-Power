import React, { useState, useEffect, useRef } from 'react'
import Header from './components/Header'
import LiveWatcher from './components/LiveWatcher'
import AgentChat from './components/AgentChat'
import ArtifactsViewer from './components/ArtifactsViewer'
import SetupWizard from './components/SetupWizard'
import SettingsModal from './components/SettingsModal'

export default function App() {
  const [health, setHealth] = useState(null)
  const [providersData, setProvidersData] = useState(null)
  const [isRefreshingHealth, setIsRefreshingHealth] = useState(false)
  const [isWizardOpen, setIsWizardOpen] = useState(false)
  const [isSettingsOpen, setIsSettingsOpen] = useState(false)

  // Watcher State (Start/Stop & Window capture)
  const [isWatcherRunning, setIsWatcherRunning] = useState(false)
  const [openWindows, setOpenWindows] = useState([])
  const [selectedHwnd, setSelectedHwnd] = useState(null)
  const [selectedTitle, setSelectedTitle] = useState('All Displays')
  const [frameData, setFrameData] = useState(null)
  const [activeRoi, setActiveRoi] = useState(null)
  const watcherWsRef = useRef(null)

  // Agent State
  const [agentEvents, setAgentEvents] = useState([])
  const [isAgentRunning, setIsAgentRunning] = useState(false)
  const [activeSteps, setActiveSteps] = useState([])
  const agentWsRef = useRef(null)

  // Fetch Open Windows
  const fetchOpenWindows = async () => {
    try {
      const res = await fetch('/api/watcher/windows')
      const data = await res.json()
      setOpenWindows(data)
      // Auto-select Unity if found and no window currently chosen
      if (!selectedHwnd && data && data.length > 0) {
        const unityWin = data.find(w => w.is_unity)
        if (unityWin) {
          setSelectedHwnd(unityWin.hwnd)
          setSelectedTitle(unityWin.title)
        }
      }
    } catch (e) {
      console.error('Error fetching open windows:', e)
    }
  }

  // Fetch Health & Settings
  const fetchHealth = async () => {
    setIsRefreshingHealth(true)
    try {
      const res = await fetch('/api/health')
      const data = await res.json()
      setHealth(data)
      setIsWatcherRunning(data.watcher_running || false)
      if (data.target_window) {
        setSelectedHwnd(data.target_window.hwnd)
        setSelectedTitle(data.target_window.title)
      }
      if (data.open_windows) {
        setOpenWindows(data.open_windows)
      }
    } catch (e) {
      console.error('Error fetching health:', e)
    } finally {
      setIsRefreshingHealth(false)
    }
  }

  const fetchProviders = async () => {
    try {
      const res = await fetch('/api/providers')
      const data = await res.json()
      setProvidersData(data)
    } catch (e) {
      console.error('Error fetching providers:', e)
    }
  }

  useEffect(() => {
    fetchHealth()
    fetchProviders()
    fetchOpenWindows()
    const interval = setInterval(fetchHealth, 10000)
    return () => clearInterval(interval)
  }, [])

  // Watcher WebSocket
  useEffect(() => {
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    const wsUrl = `${protocol}//${window.location.host}/ws/watcher`

    let ws = null
    const connectWatcher = () => {
      ws = new WebSocket(wsUrl)
      watcherWsRef.current = ws

      ws.onmessage = (event) => {
        try {
          const payload = JSON.parse(event.data)
          if (payload.type === 'FRAME') {
            setFrameData(payload)
            setIsWatcherRunning(true)
          } else if (payload.type === 'STATUS') {
            setIsWatcherRunning(payload.is_running)
          }
        } catch (e) {
          console.error('Watcher WS parse error:', e)
        }
      }

      ws.onclose = () => {
        setTimeout(connectWatcher, 2000)
      }
    }

    connectWatcher()
    return () => {
      if (ws) ws.close()
    }
  }, [])

  // Agent WebSocket
  useEffect(() => {
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    const wsUrl = `${protocol}//${window.location.host}/ws/agent`

    let ws = null
    const connectAgent = () => {
      ws = new WebSocket(wsUrl)
      agentWsRef.current = ws

      ws.onmessage = (event) => {
        try {
          const evt = JSON.parse(event.data)
          setAgentEvents(prev => [...prev.slice(-80), evt])

          if (evt.event === 'INIT') {
            setIsAgentRunning(evt.is_running)
            setActiveSteps(evt.steps || [])
          } else if (evt.event === 'AGENT_STARTED') {
            setIsAgentRunning(true)
            setIsWatcherRunning(true)
            setActiveSteps([])
          } else if (evt.event === 'PLAN_GENERATED') {
            setActiveSteps(evt.steps || [])
          } else if (evt.event === 'STEP_STARTED' || evt.event === 'STEP_COMPLETED' || evt.event === 'STEP_VERIFYING') {
            if (evt.step) {
              setActiveSteps(prev => prev.map(s => s.id === evt.step.id ? { ...s, ...evt.step } : s))
            }
          } else if (evt.event === 'AGENT_COMPLETED' || evt.event === 'AGENT_ERROR' || evt.event === 'AGENT_CANCELLED') {
            setIsAgentRunning(false)
          }
        } catch (e) {
          console.error('Agent WS parse error:', e)
        }
      }

      ws.onclose = () => {
        setTimeout(connectAgent, 2000)
      }
    }

    connectAgent()
    return () => {
      if (ws) ws.close()
    }
  }, [])

  // Watcher Start / Stop Handler
  const handleToggleWatcher = async () => {
    const nextState = !isWatcherRunning
    setIsWatcherRunning(nextState)
    const endpoint = nextState ? '/api/watcher/start' : '/api/watcher/stop'
    try {
      await fetch(endpoint, { method: 'POST' })
      if (watcherWsRef.current && watcherWsRef.current.readyState === WebSocket.OPEN) {
        watcherWsRef.current.send(JSON.stringify({ action: nextState ? 'start' : 'stop' }))
      }
    } catch (e) {
      console.error('Toggle watcher error:', e)
    }
  }

  // Select Application Window Handler
  const handleSelectWindow = async (hwnd, title) => {
    setSelectedHwnd(hwnd)
    setSelectedTitle(title)
    try {
      await fetch('/api/watcher/select-window', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ hwnd, title })
      })
      setIsWatcherRunning(true)
      if (watcherWsRef.current && watcherWsRef.current.readyState === WebSocket.OPEN) {
        watcherWsRef.current.send(JSON.stringify({ target_hwnd: hwnd, target_title: title, action: 'start' }))
      }
    } catch (e) {
      console.error('Select window error:', e)
    }
  }

  // Handlers
  const handleRoiChange = (newRoi) => {
    setActiveRoi(newRoi)
    if (watcherWsRef.current && watcherWsRef.current.readyState === WebSocket.OPEN) {
      watcherWsRef.current.send(JSON.stringify({ roi: newRoi }))
    }
  }

  const handleRunGoal = async (goal) => {
    try {
      setIsWatcherRunning(true)
      await fetch('/api/agent/run', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ goal, roi: activeRoi })
      })
    } catch (e) {
      console.error('Run goal error:', e)
    }
  }

  const handleStopGoal = async () => {
    try {
      await fetch('/api/agent/stop', { method: 'POST' })
      setIsAgentRunning(false)
    } catch (e) {
      console.error('Stop goal error:', e)
    }
  }

  const handleUpdateProvider = async (providerId, updates) => {
    try {
      const res = await fetch('/api/providers/update', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ provider_id: providerId, ...updates })
      })
      const data = await res.json()
      setProvidersData(data.settings)
    } catch (e) {
      console.error('Update provider error:', e)
    }
  }

  const handleSetActiveProvider = async (providerId) => {
    try {
      await fetch('/api/providers/active', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ provider_id: providerId })
      })
      fetchProviders()
      fetchHealth()
    } catch (e) {
      console.error('Set active provider error:', e)
    }
  }

  const handleUpdateWatcher = (updates) => {
    if (watcherWsRef.current && watcherWsRef.current.readyState === WebSocket.OPEN) {
      watcherWsRef.current.send(JSON.stringify(updates))
    }
  }

  return (
    <div className="app-container">
      {/* Navigation Header */}
      <Header 
        health={health}
        activeProvider={health?.active_provider}
        isWatcherRunning={isWatcherRunning}
        onToggleWatcher={handleToggleWatcher}
        onOpenWizard={() => setIsWizardOpen(true)}
        onOpenSettings={() => setIsSettingsOpen(true)}
        onRefreshHealth={() => { fetchHealth(); fetchOpenWindows(); }}
        isRefreshing={isRefreshingHealth}
      />

      {/* Main Workspace Layout */}
      <main className="workspace-grid">
        {/* Left Pane: The Eye (Window Watcher) */}
        <LiveWatcher 
          frameData={frameData}
          openWindows={openWindows}
          isWatcherRunning={isWatcherRunning}
          onToggleWatcher={handleToggleWatcher}
          onSelectWindow={handleSelectWindow}
          selectedHwnd={selectedHwnd}
          onRefreshWindows={fetchOpenWindows}
          onRoiChange={handleRoiChange}
          activeRoi={activeRoi}
        />

        {/* Center Pane: The Brain & Hands (Agentic Planner & Executor) */}
        <AgentChat 
          agentEvents={agentEvents}
          isRunning={isAgentRunning}
          onRunGoal={handleRunGoal}
          onStopGoal={handleStopGoal}
          activeSteps={activeSteps}
          providersData={providersData}
          onUpdateProvider={handleUpdateProvider}
          onSetActiveProvider={handleSetActiveProvider}
          onRefreshProviders={fetchProviders}
        />

        {/* Right Pane: Verifiable Antigravity Artifacts */}
        <ArtifactsViewer />
      </main>

      {/* In-Engine Health Check & Setup Wizard Modal */}
      <SetupWizard 
        isOpen={isWizardOpen}
        onClose={() => setIsWizardOpen(false)}
        health={health}
        onRefreshHealth={fetchHealth}
      />

      {/* AI Key & Provider Settings Modal */}
      <SettingsModal 
        isOpen={isSettingsOpen}
        onClose={() => setIsSettingsOpen(false)}
        providersData={providersData}
        onUpdateProvider={handleUpdateProvider}
        onSetActiveProvider={handleSetActiveProvider}
        onUpdateWatcher={handleUpdateWatcher}
        watcherSettings={providersData?.watcher}
      />
    </div>
  )
}
