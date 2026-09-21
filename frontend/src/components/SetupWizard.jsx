import React, { useState } from 'react'
import { X, CheckCircle2, AlertCircle, Wrench, RefreshCw, Download, ArrowRight, Layers, Sparkles, Play, Activity } from 'lucide-react'

export default function SetupWizard({ 
  isOpen, 
  onClose, 
  health, 
  onRefreshHealth 
}) {
  if (!isOpen) return null

  const [activeTab, setActiveTab] = useState('unity')
  const [unityProjectPath, setUnityProjectPath] = useState('F:\\Dev Stuff\\MyUnityProject')
  const [blenderExportPath, setBlenderExportPath] = useState('C:\\Users\\jashu\\AppData\\Roaming\\Blender Foundation\\Blender')
  const [exportMessage, setExportMessage] = useState(null)
  const [isExporting, setIsExporting] = useState(false)
  const [isTestingUnity, setIsTestingUnity] = useState(false)
  const [unityTestResult, setUnityTestResult] = useState(null)
  const [isTestingBlender, setIsTestingBlender] = useState(false)
  const [blenderTestResult, setBlenderTestResult] = useState(null)

  const unity = health?.unity
  const blender = health?.blender
  const detection = unity?.detection

  const handleTestUnity = async () => {
    setIsTestingUnity(true)
    setUnityTestResult(null)
    try {
      const res = await fetch('/api/wizard/test-unity', { method: 'POST' })
      const data = await res.json()
      setUnityTestResult(data)
      if (onRefreshHealth) onRefreshHealth()
    } catch (e) {
      setUnityTestResult({ success: false, message: e.message })
    } finally {
      setIsTestingUnity(false)
    }
  }

  const handleTestBlender = async () => {
    setIsTestingBlender(true)
    setBlenderTestResult(null)
    try {
      const res = await fetch('/api/wizard/test-blender', { method: 'POST' })
      const data = await res.json()
      setBlenderTestResult(data)
      if (onRefreshHealth) onRefreshHealth()
    } catch (e) {
      setBlenderTestResult({ success: false, message: e.message })
    } finally {
      setIsTestingBlender(false)
    }
  }

  const handleExportUnity = async () => {
    setIsExporting(true)
    setExportMessage(null)
    try {
      const res = await fetch('/api/wizard/export-unity-bridge', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ target_project_path: unityProjectPath })
      })
      const data = await res.json()
      if (res.ok) {
        setExportMessage({ type: 'success', text: data.message })
      } else {
        setExportMessage({ type: 'error', text: data.detail || 'Export failed' })
      }
    } catch (e) {
      setExportMessage({ type: 'error', text: e.message })
    } finally {
      setIsExporting(false)
    }
  }

  const handleExportBlender = async () => {
    setIsExporting(true)
    setExportMessage(null)
    try {
      const res = await fetch('/api/wizard/export-blender-addon', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ target_folder: blenderExportPath })
      })
      const data = await res.json()
      if (res.ok) {
        setExportMessage({ type: 'success', text: data.message })
      } else {
        setExportMessage({ type: 'error', text: data.detail || 'Export failed' })
      }
    } catch (e) {
      setExportMessage({ type: 'error', text: e.message })
    } finally {
      setIsExporting(false)
    }
  }

  return (
    <div className="modal-backdrop">
      <div className="modal-dialog" style={{ width: '720px' }}>
        {/* Header */}
        <div className="modal-header">
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            <Wrench size={18} color="var(--accent-cyan)" />
            <span style={{ fontSize: '15px', fontWeight: 600 }}>In-Engine Health Diagnostic & Setup Wizard</span>
          </div>
          <button className="action-btn" onClick={onClose} style={{ padding: '4px' }}>
            <X size={16} />
          </button>
        </div>

        {/* Tab Bar */}
        <div className="tab-bar">
          <div 
            className={`tab-item ${activeTab === 'unity' ? 'active' : ''}`}
            onClick={() => { setActiveTab('unity'); setExportMessage(null); }}
          >
            Unity 6 MCP Bridge
          </div>
          <div 
            className={`tab-item ${activeTab === 'blender' ? 'active' : ''}`}
            onClick={() => { setActiveTab('blender'); setExportMessage(null); }}
          >
            Blender MCP Addon
          </div>
        </div>

        {/* Body */}
        <div className="modal-body">
          {activeTab === 'unity' ? (
            <>
              {/* Step 1: Engine Detection */}
              <div className="glass-panel" style={{ padding: '14px', background: 'rgba(0,0,0,0.3)' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <span style={{ fontSize: '13px', fontWeight: 600, color: 'var(--accent-cyan)' }}>
                    1. Unity 6 Engine Detection
                  </span>
                  {detection?.has_unity_6_installed ? (
                    <span style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: '12px', color: 'var(--accent-emerald)' }}>
                      <CheckCircle2 size={14} /> Installed: {detection.installed_versions[0]?.version || 'Unity 6'}
                    </span>
                  ) : (
                    <span style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: '12px', color: 'var(--accent-amber)' }}>
                      <AlertCircle size={14} /> Unity 6000.3+ not detected
                    </span>
                  )}
                </div>
                <div style={{ marginTop: '8px', fontSize: '12px', color: 'var(--text-secondary)' }}>
                  Unity Hub: {detection?.is_unity_hub_running ? '🟢 Running' : '⚪ Not running'} | 
                  Unity Editor: {detection?.is_unity_editor_running ? '🟢 Editor Active' : '⚪ Editor Closed'}
                </div>
              </div>

              {/* Step 2: Connection Status & Explicit Test Button */}
              <div className="glass-panel" style={{ padding: '14px', background: 'rgba(0,0,0,0.3)' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <span style={{ fontSize: '13px', fontWeight: 600, color: 'var(--accent-cyan)' }}>
                    2. Unity MCP Bridge Handshake
                  </span>
                  <button 
                    className="action-btn primary" 
                    onClick={handleTestUnity}
                    disabled={isTestingUnity}
                    style={{ padding: '5px 14px', fontSize: '12px', display: 'flex', alignItems: 'center', gap: '6px' }}
                    title="Click to explicitly test Unity MCP Bridge"
                  >
                    <Play size={12} className={isTestingUnity ? 'spin' : ''} />
                    <span>{isTestingUnity ? 'Testing...' : 'Test'}</span>
                  </button>
                </div>

                <div style={{ marginTop: '8px', display: 'flex', alignItems: 'center', gap: '8px' }}>
                  <div className={`status-dot ${unity?.connected ? 'online' : 'offline'}`} />
                  <span style={{ fontSize: '13px', fontWeight: 500 }}>
                    {unity?.connected ? `Connected to Unity on port ${unity?.active_port}` : 'Disconnected - Bridge listener not found'}
                  </span>
                </div>

                {/* Explicit Test Result Output */}
                {unityTestResult && (
                  <div style={{ 
                    marginTop: '10px', 
                    padding: '10px 14px', 
                    borderRadius: '6px',
                    fontSize: '12px',
                    background: unityTestResult.success ? 'rgba(0, 255, 136, 0.08)' : 'rgba(255, 51, 102, 0.08)',
                    border: `1px solid ${unityTestResult.success ? 'rgba(0, 255, 136, 0.3)' : 'rgba(255, 51, 102, 0.3)'}`,
                    color: unityTestResult.success ? 'var(--accent-emerald)' : 'var(--accent-coral)'
                  }}>
                    <div style={{ fontWeight: 600, display: 'flex', alignItems: 'center', gap: '6px' }}>
                      {unityTestResult.success ? <CheckCircle2 size={14} /> : <AlertCircle size={14} />}
                      <span>{unityTestResult.success ? 'Bridge Test: PASSED' : 'Bridge Test: FAILED'}</span>
                    </div>
                    <div style={{ marginTop: '4px', color: 'var(--text-secondary)' }}>
                      {unityTestResult.message}
                    </div>
                    {unityTestResult.success && unityTestResult.scene && (
                      <div style={{ marginTop: '6px', fontSize: '11px', fontFamily: 'var(--font-mono)', color: 'var(--text-primary)' }}>
                        Scene: <strong>{unityTestResult.scene}</strong> | Root Objects: <strong>{unityTestResult.root_objects}</strong> | Port: <strong>{unityTestResult.port}</strong>
                      </div>
                    )}
                  </div>
                )}
              </div>

              {/* Step 3: 1-Click Bridge Exporter */}
              <div className="glass-panel" style={{ padding: '14px', background: 'rgba(0,0,0,0.3)' }}>
                <span style={{ fontSize: '13px', fontWeight: 600, color: 'var(--accent-cyan)' }}>
                  3. 1-Click Auto-Installer (Recommended)
                </span>
                <p style={{ fontSize: '12px', color: 'var(--text-secondary)', marginTop: '4px' }}>
                  Exports our built-in <code>EyeMCPBridge.cs</code> script directly into your Unity project's <code>Assets/Editor/</code> folder. Unity will auto-compile it in 3 seconds.
                </p>

                <div style={{ display: 'flex', gap: '8px', marginTop: '10px' }}>
                  <input 
                    type="text" 
                    className="form-input" 
                    style={{ flex: 1 }}
                    placeholder="Enter Unity project directory path..."
                    value={unityProjectPath}
                    onChange={(e) => setUnityProjectPath(e.target.value)}
                  />
                  <button 
                    className="action-btn primary" 
                    onClick={handleExportUnity}
                    disabled={isExporting || !unityProjectPath}
                  >
                    <Download size={14} />
                    <span>{isExporting ? 'Exporting...' : 'Install Bridge'}</span>
                  </button>
                </div>

                {exportMessage && (
                  <div style={{ 
                    marginTop: '10px', 
                    padding: '8px 12px', 
                    borderRadius: '4px',
                    fontSize: '12px',
                    background: exportMessage.type === 'success' ? 'rgba(0,255,136,0.1)' : 'rgba(255,51,102,0.1)',
                    color: exportMessage.type === 'success' ? 'var(--accent-emerald)' : 'var(--accent-coral)',
                    border: `1px solid ${exportMessage.type === 'success' ? 'rgba(0,255,136,0.3)' : 'rgba(255,51,102,0.3)'}`
                  }}>
                    {exportMessage.text}
                  </div>
                )}
              </div>

              {/* Step 4: Alternative Native / Package Guides */}
              <div style={{ fontSize: '12px', color: 'var(--text-muted)' }}>
                <p><strong>Alternative Options:</strong></p>
                <p>• Native Unity 6: In Unity Editor, open <em>Edit &gt; Project Settings &gt; AI &gt; Unity MCP</em> and enable relay.</p>
                <p>• Package Manager: In Unity Package Manager, click '+' and add git link <code>https://github.com/IvanMurzak/Unity-MCP.git</code> or <code>https://github.com/game4automation/io.realvirtual.mcp.git</code>.</p>
              </div>
            </>
          ) : (
            <>
              {/* Blender Tab */}
              <div className="glass-panel" style={{ padding: '14px', background: 'rgba(0,0,0,0.3)' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <span style={{ fontSize: '13px', fontWeight: 600, color: 'var(--accent-cyan)' }}>
                    Blender MCP Addon Status
                  </span>
                  <button 
                    className="action-btn primary" 
                    onClick={handleTestBlender}
                    disabled={isTestingBlender}
                    style={{ padding: '5px 14px', fontSize: '12px', display: 'flex', alignItems: 'center', gap: '6px' }}
                    title="Click to explicitly test Blender MCP Bridge"
                  >
                    <Play size={12} className={isTestingBlender ? 'spin' : ''} />
                    <span>{isTestingBlender ? 'Testing...' : 'Test'}</span>
                  </button>
                </div>

                <div style={{ marginTop: '8px', display: 'flex', alignItems: 'center', gap: '8px' }}>
                  <div className={`status-dot ${blender?.connected ? 'online' : 'offline'}`} />
                  <span style={{ fontSize: '13px', fontWeight: 500 }}>
                    {blender?.connected ? 'Connected to Blender on port 9876' : 'Disconnected - Blender Addon not active'}
                  </span>
                </div>

                {blenderTestResult && (
                  <div style={{ 
                    marginTop: '10px', 
                    padding: '10px 14px', 
                    borderRadius: '6px',
                    fontSize: '12px',
                    background: blenderTestResult.success ? 'rgba(0, 255, 136, 0.08)' : 'rgba(255, 51, 102, 0.08)',
                    border: `1px solid ${blenderTestResult.success ? 'rgba(0, 255, 136, 0.3)' : 'rgba(255, 51, 102, 0.3)'}`,
                    color: blenderTestResult.success ? 'var(--accent-emerald)' : 'var(--accent-coral)'
                  }}>
                    <div style={{ fontWeight: 600, display: 'flex', alignItems: 'center', gap: '6px' }}>
                      {blenderTestResult.success ? <CheckCircle2 size={14} /> : <AlertCircle size={14} />}
                      <span>{blenderTestResult.success ? 'Bridge Test: PASSED' : 'Bridge Test: FAILED'}</span>
                    </div>
                    <div style={{ marginTop: '4px', color: 'var(--text-secondary)' }}>
                      {blenderTestResult.message}
                    </div>
                  </div>
                )}

                <p style={{ fontSize: '12px', color: 'var(--text-secondary)', marginTop: '8px' }}>
                  Blender Bridge communicates via JSON-RPC socket on port 9876 to control mesh geometry, materials, and asset exports into Unity.
                </p>
              </div>

              <div className="glass-panel" style={{ padding: '14px', background: 'rgba(0,0,0,0.3)' }}>
                <span style={{ fontSize: '13px', fontWeight: 600, color: 'var(--accent-cyan)' }}>
                  Export Blender Addon Script
                </span>
                <p style={{ fontSize: '12px', color: 'var(--text-secondary)', marginTop: '4px' }}>
                  Save <code>eye_blender_addon.py</code> and install it in Blender via <em>Edit &gt; Preferences &gt; Add-ons &gt; Install</em>.
                </p>

                <div style={{ display: 'flex', gap: '8px', marginTop: '10px' }}>
                  <input 
                    type="text" 
                    className="form-input" 
                    style={{ flex: 1 }}
                    value={blenderExportPath}
                    onChange={(e) => setBlenderExportPath(e.target.value)}
                  />
                  <button 
                    className="action-btn primary" 
                    onClick={handleExportBlender}
                    disabled={isExporting}
                  >
                    <Download size={14} />
                    <span>Export Addon</span>
                  </button>
                </div>
              </div>
            </>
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
