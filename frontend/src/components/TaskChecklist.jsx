import React from 'react'
import { CheckCircle2, Clock, AlertTriangle, Play, Wrench, XCircle } from 'lucide-react'

export default function TaskChecklist({ steps, isRunning }) {
  if (!steps || steps.length === 0) {
    return (
      <div className="checklist-container" style={{ textAlign: 'center', padding: '24px 16px', color: 'var(--text-muted)' }}>
        <p style={{ fontSize: '13px' }}>Awaiting agent goal to synthesize task breakdown...</p>
      </div>
    )
  }

  const getStatusIcon = (status) => {
    switch (status) {
      case 'VERIFIED':
      case 'DONE':
        return <CheckCircle2 size={16} color="var(--accent-emerald)" />
      case 'RUNNING':
        return <Play size={16} color="var(--accent-cyan)" className="animate-pulse" />
      case 'SELF_CORRECTING':
        return <Wrench size={16} color="var(--accent-amber)" className="animate-spin" />
      case 'FAILED':
        return <XCircle size={16} color="var(--accent-coral)" />
      default:
        return <Clock size={16} color="var(--text-muted)" />
    }
  }

  return (
    <div className="checklist-container">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <span style={{ fontSize: '11px', fontWeight: 600, color: 'var(--text-secondary)', textTransform: 'uppercase' }}>
          Autonomous Action Breakdown ({steps.filter(s => s.status === 'VERIFIED').length}/{steps.length})
        </span>
        {isRunning && (
          <span style={{ fontSize: '11px', color: 'var(--accent-cyan)', fontFamily: 'var(--font-mono)' }}>
            ⚡ EXECUTING
          </span>
        )}
      </div>

      <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
        {steps.map(step => (
          <div key={step.id || step.task} className={`step-card ${step.status || 'PENDING'}`}>
            <div style={{ marginTop: '2px' }}>
              {getStatusIcon(step.status)}
            </div>
            <div style={{ flex: 1, minWidth: 0 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '8px' }}>
                <span style={{ fontSize: '13px', fontWeight: 500 }}>
                  {step.task}
                </span>
                <span className={`step-badge ${step.status || 'PENDING'}`}>
                  {step.status || 'PENDING'}
                </span>
              </div>
              <div style={{ display: 'flex', gap: '12px', marginTop: '4px', fontSize: '11px', color: 'var(--text-muted)', fontFamily: 'var(--font-mono)' }}>
                <span>Tool: <strong style={{ color: 'var(--accent-cyan)' }}>{step.tool}</strong></span>
                {step.verification && (
                  <span style={{ color: 'var(--accent-emerald)' }}>{step.verification}</span>
                )}
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}
