import React, { useState } from 'react'
import { X, Cpu, Key, Check, Wifi, AlertTriangle, RefreshCw, Sliders } from 'lucide-react'

export default function SettingsModal({ 
  isOpen, 
  onClose, 
  providersData, 
  onUpdateProvider, 
  onSetActiveProvider, 
  onUpdateWatcher, 
  watcherSettings 
}) {
  if (!isOpen) return null

  const [activeTab, setActiveTab] = useState('providers')
  const [selectedProviderId, setSelectedProviderId] = useState(providersData?.active_provider || 'gemini')
  const [keyInput, setKeyInput] = useState('')
  const [urlInput, setUrlInput] = useState('')
  const [modelInput, setModelInput] = useState('')
  const [testStatus, setTestStatus] = useState({})
  const [isTesting, setIsTesting] = useState(false)

  const providers = providersData?.providers || {}
  const currentP = providers[selectedProviderId] || {}

  const handleSelectProvider = (id) => {
    setSelectedProviderId(id)
    const p = providers[id] || {}
    setKeyInput(p.api_key_masked || '')
    setUrlInput(p.base_url || '')
    setModelInput(p.model || '')
    setTestStatus({})
  }

  const handleSaveCurrent = async () => {
    await onUpdateProvider(selectedProviderId, {
      api_key: keyInput,
      base_url: urlInput,
      model: modelInput
    })
  }

  const handleTestConnection = async (id) => {
    setIsTesting(true)
    setTestStatus({ ...testStatus, [id]: { testing: true } })
    try {
      const res = await fetch(`/api/providers/test/${id}`, { method: 'POST' })
      const data = await res.json()
      setTestStatus({ ...testStatus, [id]: data })
    } catch (e) {
      setTestStatus({ ...testStatus, [id]: { success: false, message: e.message } })
    } finally {
      setIsTesting(false)
    }
  }

  return (
    <div className="modal-backdrop">
      <div className="modal-dialog" style={{ width: '740px' }}>
        {/* Header */}
        <div className="modal-header">
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            <Cpu size={18} color="var(--accent-cyan)" />
            <span style={{ fontSize: '15px', fontWeight: 600 }}>Settings & AI Provider Manager</span>
          </div>
          <button className="action-btn" onClick={onClose} style={{ padding: '4px' }}>
            <X size={16} />
          </button>
        </div>

        {/* Tab Bar */}
        <div className="tab-bar">
          <div 
            className={`tab-item ${activeTab === 'providers' ? 'active' : ''}`}
            onClick={() => setActiveTab('providers')}
          >
            AI Providers & Keys
          </div>
          <div 
            className={`tab-item ${activeTab === 'watcher' ? 'active' : ''}`}
            onClick={() => setActiveTab('watcher')}
          >
            Watcher Sensitivity
          </div>
        </div>

        {/* Body */}
        <div className="modal-body">
          {activeTab === 'providers' ? (
            <div style={{ display: 'grid', gridTemplateColumns: '220px 1fr', gap: '16px' }}>
              {/* Left: Provider List */}
              <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
                {Object.entries(providers).map(([id, p]) => {
                  const isActive = providersData?.active_provider === id
                  const isSelected = selectedProviderId === id
                  return (
                    <div 
                      key={id}
                      onClick={() => handleSelectProvider(id)}
                      style={{
                        padding: '10px 12px',
                        background: isSelected ? 'rgba(0,240,255,0.1)' : 'rgba(255,255,255,0.02)',
                        border: `1px solid ${isSelected ? 'var(--accent-cyan)' : 'var(--border-subtle)'}`,
                        borderRadius: '6px',
                        cursor: 'pointer',
                        display: 'flex',
                        flexDirection: 'column',
                        gap: '2px',
                        transition: 'all 0.2s ease'
                      }}
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                        <span style={{ fontSize: '12px', fontWeight: 600, color: isSelected ? 'var(--accent-cyan)' : 'var(--text-primary)' }}>
                          {p.name}
                        </span>
                        {isActive && (
                          <span style={{ fontSize: '9px', background: 'var(--accent-cyan)', color: '#000', padding: '1px 5px', borderRadius: '3px', fontWeight: 'bold' }}>
                            ACTIVE
                          </span>
                        )}
                      </div>
                      <span style={{ fontSize: '10px', color: 'var(--text-muted)', fontFamily: 'var(--font-mono)' }}>
                        {p.model}
                      </span>
                    </div>
                  )
                })}
              </div>

              {/* Right: Selected Provider Config */}
              <div className="glass-panel" style={{ padding: '16px', display: 'flex', flexDirection: 'column', gap: '14px' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <span style={{ fontSize: '14px', fontWeight: 600 }}>{currentP.name}</span>
                  {providersData?.active_provider !== selectedProviderId ? (
                    <button 
                      className="action-btn primary"
                      onClick={() => onSetActiveProvider(selectedProviderId)}
                      style={{ padding: '4px 10px', fontSize: '11px' }}
                    >
                      Set As Active Provider
                    </button>
                  ) : (
                    <span style={{ fontSize: '11px', color: 'var(--accent-emerald)', display: 'flex', alignItems: 'center', gap: '4px' }}>
                      <Check size={14} /> Currently Active
                    </span>
                  )}
                </div>

                <div className="form-group">
                  <label className="form-label">API Key / Token</label>
                  <input 
                    type="password"
                    className="form-input"
                    placeholder={currentP.is_local ? "Not required for local endpoints" : "Enter API Key..."}
                    value={keyInput}
                    onChange={(e) => setKeyInput(e.target.value)}
                  />
                </div>

                <div className="form-group">
                  <label className="form-label">Base URL</label>
                  <input 
                    type="text"
                    className="form-input"
                    value={urlInput}
                    onChange={(e) => setUrlInput(e.target.value)}
                  />
                </div>

                <div className="form-group">
                  <label className="form-label">Model Identifier</label>
                  <input 
                    type="text"
                    className="form-input"
                    value={modelInput}
                    onChange={(e) => setModelInput(e.target.value)}
                  />
                </div>

                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: '6px' }}>
                  <button 
                    className="action-btn"
                    onClick={() => handleTestConnection(selectedProviderId)}
                    disabled={isTesting}
                  >
                    <Wifi size={14} className={isTesting ? 'animate-pulse' : ''} />
                    <span>Test Connection</span>
                  </button>

                  <button className="action-btn primary" onClick={handleSaveCurrent}>
                    Save Settings
                  </button>
                </div>

                {/* Test Feedback */}
                {testStatus[selectedProviderId] && (
                  <div style={{
                    padding: '8px 12px',
                    borderRadius: '4px',
                    fontSize: '12px',
                    background: testStatus[selectedProviderId].success ? 'rgba(0,255,136,0.1)' : 'rgba(255,51,102,0.1)',
                    color: testStatus[selectedProviderId].success ? 'var(--accent-emerald)' : 'var(--accent-coral)',
                    border: `1px solid ${testStatus[selectedProviderId].success ? 'rgba(0,255,136,0.3)' : 'rgba(255,51,102,0.3)'}`
                  }}>
                    {testStatus[selectedProviderId].message}
                  </div>
                )}
              </div>
            </div>
          ) : (
            /* Watcher Tab */
            <div className="glass-panel" style={{ padding: '20px', display: 'flex', flexDirection: 'column', gap: '16px' }}>
              <div className="form-group">
                <label className="form-label">Capture Stream Rate (FPS): {watcherSettings?.fps || 2.0} FPS</label>
                <input 
                  type="range"
                  min="0.5"
                  max="5.0"
                  step="0.5"
                  value={watcherSettings?.fps || 2.0}
                  onChange={(e) => onUpdateWatcher({ fps: parseFloat(e.target.value) })}
                />
              </div>

              <div className="form-group">
                <label className="form-label">Perceptual Diff Threshold (%): {watcherSettings?.diff_threshold || 4.0}%</label>
                <input 
                  type="range"
                  min="1.0"
                  max="15.0"
                  step="0.5"
                  value={watcherSettings?.diff_threshold || 4.0}
                  onChange={(e) => onUpdateWatcher({ diff_threshold: parseFloat(e.target.value) })}
                />
                <span style={{ fontSize: '11px', color: 'var(--text-muted)' }}>
                  Lower threshold triggers visual events on subtler scene changes.
                </span>
              </div>
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="modal-footer">
          <button className="action-btn" onClick={onClose}>
            Close
          </button>
        </div>
      </div>
    </div>
  )
}
