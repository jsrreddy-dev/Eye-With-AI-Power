import { useEffect, useState } from 'react'
import { api, useSocket } from './api'

const STORE = 'eye.runs.v2'
const KEEP = 30

function load() {
  try { return JSON.parse(localStorage.getItem(STORE)) || [] } catch { return [] }
}

/** Runs of the agent (goal, plan, steps, result), live from /ws/agent and kept across reloads. */
export function useAgent() {
  const [runs, setRuns] = useState(load)
  const [running, setRunning] = useState(false)

  useEffect(() => {
    // Screenshots are large; keep only the text when saving.
    const slim = runs.slice(-KEEP).map((r) => ({ ...r, images: undefined,
      items: r.items.map((i) => (i.image ? { ...i, image: null, hadImage: true } : i)) }))
    try { localStorage.setItem(STORE, JSON.stringify(slim)) } catch { /* storage full: not critical */ }
  }, [runs])

  const updateLast = (fn) => setRuns((rs) => (rs.length ? [...rs.slice(0, -1), fn(rs[rs.length - 1])] : rs))
  const newRun = (goal, status = 'running') => ({ id: Date.now(), goal, status, items: [], plan: [], thinking: null, result: null })

  const onEvent = (e) => {
    switch (e.event) {
      case 'INIT':
        setRunning(e.is_running)
        if (!e.is_running) {
          // A run that was in flight when the page closed has finished since.
          setRuns((rs) => rs.map((r) => (r.status === 'running' || r.status === 'starting' ? { ...r, status: 'unknown', thinking: null } : r)))
        } else {
          setRuns((rs) => {
            const last = rs[rs.length - 1]
            if (last && last.goal === e.current_goal && last.status === 'running') return rs
            return [...rs, { ...newRun(e.current_goal), plan: e.steps || [],
              items: (e.execution_log || []).map((s, i) => ({ kind: 'step', id: `init${i}`, ...s })) }]
          })
        }
        break
      case 'AGENT_STARTED':
        setRunning(true)
        setRuns((rs) => {
          const last = rs[rs.length - 1]
          if (last && last.status === 'starting' && last.goal === e.goal) {
            return [...rs.slice(0, -1), { ...last, status: 'running', provider: e.provider, model: e.model }]
          }
          return [...rs, { ...newRun(e.goal), provider: e.provider, model: e.model }]
        })
        break
      case 'AGENT_THINKING':
        updateLast((r) => ({ ...r, thinking: e.message }))
        break
      case 'AGENT_MESSAGE':
        updateLast((r) => ({ ...r, items: [...r.items, { kind: 'text', id: `t${e.timestamp}`, text: e.text }] }))
        break
      case 'PLAN_UPDATED':
        updateLast((r) => ({ ...r, plan: e.steps }))
        break
      case 'STEP_STARTED':
        updateLast((r) => ({ ...r, thinking: null, items: [...r.items, { kind: 'step', id: e.call_id, tool: e.tool, args: e.args, status: 'RUNNING' }] }))
        break
      case 'STEP_COMPLETED':
        updateLast((r) => ({
          ...r,
          items: r.items.map((i) => (i.kind === 'step' && i.id === e.call_id
            ? { ...i, status: e.status, summary: e.summary, duration_ms: e.duration_ms, image: e.image, args: e.args } : i)),
        }))
        break
      case 'AGENT_COMPLETED':
      case 'AGENT_CANCELLED':
      case 'AGENT_ERROR':
        setRunning(false)
        updateLast((r) => ({ ...r, status: e.outcome, thinking: null, result: e,
          items: r.items.map((i) => (i.status === 'RUNNING' ? { ...i, status: 'STOPPED' } : i)) }))
        break
      default:
    }
  }

  const [connected] = useSocket('/ws/agent', onEvent)

  const start = async (goal, images = []) => {
    setRuns((rs) => [...rs, { ...newRun(goal, 'starting'), images }])
    try {
      await api('/api/agent/run', { method: 'POST', body: { goal, images } })
    } catch (err) {
      updateLast((r) => ({ ...r, status: 'error', result: { outcome: 'error', summary: err.message } }))
    }
  }

  const undo = async (id) => {
    const run = runs.find((r) => r.id === id)
    await api('/api/agent/undo-unity', { method: 'POST', body: run.result.unity_undo })
    setRuns((rs) => rs.map((r) => (r.id === id ? { ...r, undone: true } : r)))
  }

  const stop = () => api('/api/agent/stop', { method: 'POST' }).catch(() => {})

  const clear = async () => {
    await api('/api/agent/reset', { method: 'POST' })
    setRuns([])
  }

  return { runs, running, connected, start, stop, clear, undo }
}
