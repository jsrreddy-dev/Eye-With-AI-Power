import React, { useState, useRef, useEffect } from 'react'
import { Send, Square, Terminal, Cpu, CheckCircle, AlertCircle, Wrench, Sparkles } from 'lucide-react'
import TaskChecklist from './TaskChecklist'
import ModelSelectorBar from './ModelSelectorBar'

export default function AgentChat({ 
  agentEvents, 
  isRunning, 
  onRunGoal, 
  onStopGoal, 
  activeSteps,
  providersData,
  onUpdateProvider,
  onSetActiveProvider,
  onRefreshProviders
}) {
  const [goalText, setGoalText] = useState('')
  const terminalEndRef = useRef(null)

  const sampleGoals = [
    "Spawn Sun Light & 3 Floating Glowing Spheres in Unity",
    "Create Physics Playground with Ground Plane & Dynamic Rigidbodies",
    "Build Main Menu UI Canvas with Start & Options Buttons",
    "Blender: Generate 3D Suzanne Monkey with Metallic Shader"
  ]

  useEffect(() => {
    terminalEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [agentEvents])

  const handleSubmit = (e) => {
    e.preventDefault()
    if (!goalText.trim() || isRunning) return
    onRunGoal(goalText)
  }

  const handleSelectSample = (sample) => {
    setGoalText(sample)
  }

  return (
    <div className="glass-panel agent-chat-box">
      {/* Prompt Bar */}
      <div className="agent-prompt-bar">
        <form onSubmit={handleSubmit} className="prompt-input-row">
          <input 
            type="text"
            className="prompt-input"
            placeholder="Command Agent: 'Spawn a point light, create 3 floating spheres with physics, and verify layout'..."
            value={goalText}
            onChange={(e) => setGoalText(e.target.value)}
            disabled={isRunning}
          />
          {isRunning ? (
            <button type="button" className="action-btn danger" onClick={onStopGoal}>
              <Square size={14} />
              <span>Stop</span>
            </button>
          ) : (
            <button type="submit" className="action-btn primary" disabled={!goalText.trim()}>
              <Sparkles size={14} />
              <span>Synthesize & Act</span>
            </button>
          )}
        </form>

        {/* OpenCode-Style AI Provider & Model Selector directly under prompt */}
        <ModelSelectorBar 
          providersData={providersData}
          onSetActiveProvider={onSetActiveProvider}
          onUpdateProvider={onUpdateProvider}
          onRefreshProviders={onRefreshProviders}
        />

        {/* Quick Sample Chips */}
        <div className="sample-prompts-row">
          {sampleGoals.map((sample, idx) => (
            <div 
              key={idx} 
              className="sample-chip" 
              onClick={() => handleSelectSample(sample)}
            >
              {sample}
            </div>
          ))}
        </div>
      </div>

      {/* Task Checklist Breakdown */}
      <TaskChecklist steps={activeSteps} isRunning={isRunning} />

      {/* Execution Terminal */}
      <div style={{ padding: '8px 16px', background: 'rgba(0,0,0,0.4)', borderBottom: '1px solid var(--border-subtle)', display: 'flex', alignItems: 'center', gap: '8px' }}>
        <Terminal size={14} color="var(--accent-cyan)" />
        <span style={{ fontSize: '11px', fontWeight: 600, color: 'var(--text-secondary)', textTransform: 'uppercase' }}>
          MCP Execution Terminal & Telemetry
        </span>
      </div>

      <div className="execution-terminal">
        {agentEvents.length === 0 ? (
          <div className="term-line info">
            [Awaiting Agent Prompt] Ready to orchestrate Unity 6 & Blender via deterministic MCP tools.
          </div>
        ) : (
          agentEvents.map((evt, idx) => {
            if (evt.event === 'AGENT_STARTED') {
              return (
                <div key={idx} className="term-line cyan">
                  &gt; [AGENT_START] Goal: "{evt.goal}"
                </div>
              )
            } else if (evt.event === 'AGENT_THINKING') {
              return (
                <div key={idx} className="term-line info">
                  ⚡ [REASON] {evt.message}
                </div>
              )
            } else if (evt.event === 'STEP_STARTED') {
              return (
                <div key={idx} className="term-line cyan">
                  ▶ [MCP_DISPATCH] &lt;{evt.tool}&gt; {JSON.stringify(evt.args || {})}
                </div>
              )
            } else if (evt.event === 'STEP_VERIFYING') {
              return (
                <div key={idx} className="term-line info">
                  👁️ [WATCHER_VERIFY] Directing eye to verify viewport result...
                </div>
              )
            } else if (evt.event === 'AGENT_SELF_CORRECTING') {
              return (
                <div key={idx} className="term-line amber">
                  🛠️ [SELF_CORRECTION] {evt.message}
                </div>
              )
            } else if (evt.event === 'STEP_COMPLETED') {
              return (
                <div key={idx} className="term-line emerald">
                  ✔ [MCP_SUCCESS] &lt;{evt.step?.tool}&gt; {JSON.stringify(evt.result || {})} | Diff: {evt.verification?.diff_pct}%
                </div>
              )
            } else if (evt.event === 'AGENT_COMPLETED') {
              return (
                <div key={idx} className="term-line emerald" style={{ fontWeight: 'bold' }}>
                  ★ [GOAL_VERIFIED] Completed {evt.total_tools} MCP operations. Visual verification: {evt.verification?.status}.
                </div>
              )
            } else if (evt.event === 'AGENT_ERROR') {
              return (
                <div key={idx} className="term-line coral">
                  ✖ [AGENT_ERROR] {evt.error}
                </div>
              )
            }
            return null
          })
        )}
        <div ref={terminalEndRef} />
      </div>
    </div>
  )
}
