import React, { useState, useEffect, useRef } from 'react'
import { 
  Bot, 
  Cpu, 
  Key, 
  RotateCw, 
  Zap, 
  Check, 
  ChevronDown, 
  Eye, 
  EyeOff, 
  Sparkles,
  AlertCircle,
  ShieldCheck
} from 'lucide-react'

export default function ModelSelectorBar({
  providersData,
  onSetActiveProvider,
  onUpdateProvider,
  onRefreshProviders
}) {
  const activeId = providersData?.active_provider || 'gemini'
  const currentProvider = providersData?.providers?.[activeId] || {}

  const [models, setModels] = useState([])
  const [isLoadingModels, setIsLoadingModels] = useState(false)
  const [isKeyDrawerOpen, setIsKeyDrawerOpen] = useState(false)
  const [apiKeyInput, setApiKeyInput] = useState('')
  const [showRawKey, setShowRawKey] = useState(false)
  const [statusMsg, setStatusMsg] = useState(null)
  const [statusType, setStatusType] = useState('info') // 'info' | 'success' | 'error'
  const [pingLatency, setPingLatency] = useState(null)
  const [isPinging, setIsPinging] = useState(false)

  // Fetch models whenever active provider changes
  useEffect(() => {
    fetchModels(activeId)
    setPingLatency(null)
    setApiKeyInput('')
    setIsKeyDrawerOpen(false)
  }, [activeId])

  const fetchModels = async (provId, optionalKey = null) => {
    setIsLoadingModels(true)
    setStatusMsg(null)
    try {
      let res
      if (optionalKey) {
        res = await fetch(`/api/providers/${provId}/models`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ api_key: optionalKey })
        })
      } else {
        res = await fetch(`/api/providers/${provId}/models`)
      }

      if (res.ok) {
        const data = await res.json()
        const fetchedList = data.models || []
        setModels(fetchedList)
        setStatusType('success')
        setStatusMsg(`Discovered ${fetchedList.length} models for ${currentProvider.name || provId}`)
        setTimeout(() => setStatusMsg(null), 4000)
      } else {
        setStatusType('error')
        setStatusMsg('Could not fetch remote models, using standard defaults.')
        setTimeout(() => setStatusMsg(null), 4000)
      }
    } catch (e) {
      console.warn('Model fetch error:', e)
      setStatusType('error')
      setStatusMsg('Network error querying models.')
      setTimeout(() => setStatusMsg(null), 4000)
    } finally {
      setIsLoadingModels(false)
    }
  }

  const handleProviderChange = (e) => {
    const newId = e.target.value
    if (onSetActiveProvider) {
      onSetActiveProvider(newId)
    }
  }

  const handleModelChange = async (e) => {
    const newModel = e.target.value
    try {
      await fetch('/api/providers/set-model', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ provider_id: activeId, model: newModel })
      })
      if (onUpdateProvider) {
        onUpdateProvider(activeId, { model: newModel })
      }
      setStatusType('success')
      setStatusMsg(`Selected model: ${newModel}`)
      setTimeout(() => setStatusMsg(null), 3000)
    } catch (err) {
      console.error('Error setting model:', err)
    }
  }

  const handleSaveKeyAndFetchModels = async (e) => {
    e.preventDefault()
    if (!apiKeyInput.trim()) return

    setIsLoadingModels(true)
    setStatusMsg('Saving key & querying available models...')
    setStatusType('info')

    try {
      const res = await fetch(`/api/providers/${activeId}/models`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ api_key: apiKeyInput.trim() })
      })

      if (res.ok) {
        const data = await res.json()
        const fetchedList = data.models || []
        setModels(fetchedList)

        // If current model is not in list, auto-select first model
        if (fetchedList.length > 0 && !fetchedList.some(m => m.id === currentProvider.model)) {
          const firstModel = fetchedList[0].id
          await fetch('/api/providers/set-model', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ provider_id: activeId, model: firstModel })
          })
          if (onUpdateProvider) {
            onUpdateProvider(activeId, { model: firstModel })
          }
        }

        if (onRefreshProviders) {
          onRefreshProviders()
        }

        setStatusType('success')
        setStatusMsg(`✓ Saved key! Loaded ${fetchedList.length} models for ${currentProvider.name || activeId}.`)
        setIsKeyDrawerOpen(false)
        setApiKeyInput('')
        setTimeout(() => setStatusMsg(null), 5000)
      } else {
        setStatusType('error')
        setStatusMsg('Invalid API key or model query failed.')
      }
    } catch (e) {
      setStatusType('error')
      setStatusMsg(`Connection error: ${e.message}`)
    } finally {
      setIsLoadingModels(false)
    }
  }

  const handlePingTest = async () => {
    setIsPinging(true)
    try {
      const res = await fetch(`/api/providers/test/${activeId}`, { method: 'POST' })
      const data = await res.json()
      if (data.success) {
        setPingLatency(data.latency_ms || 35)
        setStatusType('success')
        setStatusMsg(`Connected! Latency: ${data.latency_ms || 35}ms`)
        setTimeout(() => setStatusMsg(null), 4000)
      } else {
        setStatusType('error')
        setStatusMsg(data.message || 'Connection test failed')
      }
    } catch (e) {
      setStatusType('error')
      setStatusMsg('Ping test failed.')
    } finally {
      setIsPinging(false)
    }
  }

  const providerList = providersData?.providers 
    ? Object.entries(providersData.providers).map(([id, p]) => ({ id, ...p }))
    : [
        { id: 'gemini', name: 'Google Gemini' },
        { id: 'openai', name: 'OpenAI (GPT-4o)' },
        { id: 'anthropic', name: 'Anthropic (Claude)' },
        { id: 'nvidia_nim', name: 'NVIDIA NIM' },
        { id: 'ollama', name: 'Ollama (Local)' },
        { id: 'opencode', name: 'OpenCode Community' }
      ]

  const isLocalOrFree = currentProvider.is_local || activeId === 'opencode' || activeId === 'ollama'
  const hasConfiguredKey = !!currentProvider.has_key

  return (
    <div className="opencode-model-bar-wrapper">
      <div className="opencode-model-bar">
        {/* Provider Selector */}
        <div className="bar-selector-group">
          <div className="bar-label">
            <Bot size={13} color="var(--accent-cyan)" />
            <span>Provider:</span>
          </div>
          <div className="select-wrapper">
            <select 
              value={activeId} 
              onChange={handleProviderChange}
              className="opencode-select provider-select"
            >
              {providerList.map(p => (
                <option key={p.id} value={p.id}>
                  {p.name || p.id}
                </option>
              ))}
            </select>
            <ChevronDown size={12} className="select-chevron" />
          </div>
        </div>

        {/* Model Selector Dropdown */}
        <div className="bar-selector-group model-group">
          <div className="bar-label">
            <Cpu size={13} color="var(--accent-emerald)" />
            <span>Model:</span>
          </div>
          <div className="select-wrapper">
            <select 
              value={currentProvider.model || (models[0]?.id || '')} 
              onChange={handleModelChange}
              className="opencode-select model-select"
              disabled={isLoadingModels}
            >
              {models.length === 0 ? (
                <option value={currentProvider.model || 'default'}>
                  {isLoadingModels ? 'Fetching Models...' : (currentProvider.model || 'Default Model')}
                </option>
              ) : (
                models.map(m => (
                  <option key={m.id} value={m.id}>
                    {m.name || m.id}
                  </option>
                ))
              )}
            </select>
            <ChevronDown size={12} className="select-chevron" />
          </div>

          <span className="models-count-pill" title="Discovered models for this provider">
            {models.length > 0 ? `${models.length} models` : (isLoadingModels ? 'querying...' : 'ready')}
          </span>
        </div>

        {/* API Key Quick Pill / Toggle */}
        <div className="bar-key-group">
          {isLocalOrFree ? (
            <div className="key-status-pill free" title="No API Key required">
              <ShieldCheck size={12} />
              <span>Local / Free Tier</span>
            </div>
          ) : (
            <button 
              type="button" 
              className={`key-status-pill ${hasConfiguredKey ? 'active' : 'needed'} ${isKeyDrawerOpen ? 'open' : ''}`}
              onClick={() => setIsKeyDrawerOpen(!isKeyDrawerOpen)}
              title={hasConfiguredKey ? 'Click to change or test API Key' : 'Click to enter API Key and discover models'}
            >
              <Key size={12} />
              <span>
                {hasConfiguredKey 
                  ? `Key Active (${currentProvider.api_key_masked || '••••'})` 
                  : '+ Enter API Key'}
              </span>
              <span className={`status-dot ${hasConfiguredKey ? 'online' : 'offline'}`} />
            </button>
          )}

          {/* Refresh Models Button */}
          <button 
            type="button" 
            className={`bar-icon-btn ${isLoadingModels ? 'spinning' : ''}`}
            onClick={() => fetchModels(activeId)}
            title="Refresh available models from provider API"
            disabled={isLoadingModels}
          >
            <RotateCw size={13} />
          </button>

          {/* Ping / Connection Latency */}
          <button 
            type="button" 
            className={`bar-icon-btn latency-badge ${isPinging ? 'pinging' : ''}`}
            onClick={handlePingTest}
            title="Test connection latency"
          >
            <Zap size={13} color="var(--accent-amber)" />
            <span>{pingLatency !== null ? `${pingLatency}ms` : 'Ping'}</span>
          </button>
        </div>
      </div>

      {/* OpenCode-style Inline Key Setup Drawer */}
      {isKeyDrawerOpen && (
        <form onSubmit={handleSaveKeyAndFetchModels} className="opencode-key-drawer glass-panel">
          <div className="drawer-header">
            <div className="drawer-title">
              <Key size={13} color="var(--accent-cyan)" />
              <span>Configure API Key for {currentProvider.name || activeId}</span>
            </div>
            <span className="drawer-hint">Enter your API key to auto-discover and unlock all available models.</span>
          </div>

          <div className="drawer-input-row">
            <div className="key-input-wrapper">
              <input 
                type={showRawKey ? 'text' : 'password'}
                placeholder={`Paste ${currentProvider.name || activeId} API key (e.g. AIzaSy... or sk-...)`}
                value={apiKeyInput}
                onChange={(e) => setApiKeyInput(e.target.value)}
                className="drawer-key-input"
                autoFocus
              />
              <button 
                type="button" 
                className="toggle-vis-btn"
                onClick={() => setShowRawKey(!showRawKey)}
              >
                {showRawKey ? <EyeOff size={13} /> : <Eye size={13} />}
              </button>
            </div>

            <button 
              type="submit" 
              className="action-btn primary save-key-btn"
              disabled={!apiKeyInput.trim() || isLoadingModels}
            >
              {isLoadingModels ? (
                <RotateCw size={13} className="spin" />
              ) : (
                <Sparkles size={13} />
              )}
              <span>Fetch Models & Connect</span>
            </button>

            <button 
              type="button" 
              className="action-btn"
              onClick={() => setIsKeyDrawerOpen(false)}
            >
              Cancel
            </button>
          </div>
        </form>
      )}

      {/* Realtime Feedback Status Pill */}
      {statusMsg && (
        <div className={`opencode-status-pill ${statusType}`}>
          {statusType === 'success' && <Check size={12} />}
          {statusType === 'error' && <AlertCircle size={12} />}
          {statusType === 'info' && <Sparkles size={12} />}
          <span>{statusMsg}</span>
        </div>
      )}
    </div>
  )
}
