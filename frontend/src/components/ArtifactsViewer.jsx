import React, { useState, useEffect } from 'react'
import { FileText, CheckSquare, Activity, RefreshCw } from 'lucide-react'

export default function ArtifactsViewer() {
  const [artifacts, setArtifacts] = useState({})
  const [activeTab, setActiveTab] = useState('task_checklist.md')
  const [isLoading, setIsLoading] = useState(false)

  const fetchArtifacts = async () => {
    setIsLoading(true)
    try {
      const res = await fetch('/api/artifacts')
      const data = await res.json()
      setArtifacts(data)
    } catch (e) {
      console.error(e)
    } finally {
      setIsLoading(false)
    }
  }

  useEffect(() => {
    fetchArtifacts()
    const interval = setInterval(fetchArtifacts, 4000)
    return () => clearInterval(interval)
  }, [])

  const currentContent = artifacts[activeTab] || 'No artifact generated yet.'

  return (
    <div className="glass-panel pane-col">
      {/* Header */}
      <div className="pane-header">
        <div className="pane-title">
          <FileText size={16} />
          <span>Antigravity Artifacts</span>
        </div>
        <button 
          className="action-btn"
          onClick={fetchArtifacts}
          disabled={isLoading}
          style={{ padding: '3px 8px', fontSize: '11px' }}
        >
          <RefreshCw size={12} className={isLoading ? 'animate-spin' : ''} />
          <span>Sync</span>
        </button>
      </div>

      {/* Artifact Tabs */}
      <div className="tab-bar" style={{ padding: '0 8px' }}>
        <div 
          className={`tab-item ${activeTab === 'task_checklist.md' ? 'active' : ''}`}
          onClick={() => setActiveTab('task_checklist.md')}
          style={{ padding: '6px 10px', fontSize: '11px' }}
        >
          Checklist
        </div>
        <div 
          className={`tab-item ${activeTab === 'execution_log.md' ? 'active' : ''}`}
          onClick={() => setActiveTab('execution_log.md')}
          style={{ padding: '6px 10px', fontSize: '11px' }}
        >
          Trace Logs
        </div>
        <div 
          className={`tab-item ${activeTab === 'visual_verification.md' ? 'active' : ''}`}
          onClick={() => setActiveTab('visual_verification.md')}
          style={{ padding: '6px 10px', fontSize: '11px' }}
        >
          Visual Report
        </div>
      </div>

      {/* Artifact Content Viewer */}
      <div style={{ flex: 1, padding: '14px', overflowY: 'auto', background: '#050608', fontFamily: 'var(--font-mono)', fontSize: '11.5px', lineHeight: '1.6', color: 'var(--text-secondary)' }}>
        <pre style={{ whiteSpace: 'pre-wrap', wordBreak: 'break-word' }}>
          {currentContent}
        </pre>
      </div>
    </div>
  )
}
