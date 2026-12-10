import { useEffect, useRef, useState } from 'react'
import { AlertTriangle, ArrowUp, Check, Circle, ImagePlus, LoaderCircle, RotateCcw, Square, Undo2, Wrench, X } from 'lucide-react'
import { toolEngine, toolLabel } from '../api'

const MAX_IMAGES = 4
const MAX_SIDE = 1568 // larger images are downscaled by the AI providers anyway

/** A reference image as {mime, data}: re-encoded to JPEG and capped at MAX_SIDE so requests stay small. */
async function toAttachment(file) {
  try {
    const bitmap = await createImageBitmap(file)
    const scale = Math.min(1, MAX_SIDE / Math.max(bitmap.width, bitmap.height))
    const canvas = document.createElement('canvas')
    canvas.width = Math.round(bitmap.width * scale)
    canvas.height = Math.round(bitmap.height * scale)
    const ctx = canvas.getContext('2d')
    ctx.fillStyle = '#fff' // transparent areas would turn black in JPEG
    ctx.fillRect(0, 0, canvas.width, canvas.height)
    ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height)
    return { mime: 'image/jpeg', data: canvas.toDataURL('image/jpeg', 0.88).split(',')[1] }
  } catch {
    return null // not a decodable image
  }
}

const SUGGESTIONS = {
  unity: [
    'Add a ground plane and a red ball that falls onto it',
    'Make a main menu with Play and Quit buttons',
    'Light the scene like a warm sunset',
  ],
  blender: [
    'Model a simple low-poly tree',
    'Make a shiny gold torus and show me a render',
  ],
  both: ['Model a crate in Blender and bring it into my Unity scene'],
}

const STATUS_TEXT = {
  completed: 'Finished', step_limit: 'Stopped at the step limit', cancelled: 'Stopped', error: "Couldn't finish",
  unknown: 'Finished while this window was closed', starting: 'Starting…', running: 'Working…',
}

function StepIcon({ status }) {
  if (status === 'RUNNING') return <LoaderCircle className="spin" size={14} aria-label="Running" />
  if (status === 'SUCCESS') return <Check size={14} aria-label="Done" />
  if (status === 'FAILED') return <X size={14} aria-label="Failed" />
  return <Circle size={10} aria-label="Stopped" />
}

function Step({ item, onImage }) {
  const engine = toolEngine(item.tool)
  const hasArgs = item.args && Object.keys(item.args).length > 0
  return (
    <li className={`step step-${(item.status || '').toLowerCase()}`}>
      <span className="step-mark"><StepIcon status={item.status} /></span>
      <div className="step-body">
        <div className="step-head">
          <span className="step-title">{toolLabel(item.tool)}</span>
          {engine !== 'eye' && <span className={`engine-tag tag-${engine}`}>{engine === 'unity' ? 'Unity' : 'Blender'}</span>}
          {item.duration_ms != null && <span className="step-time">{item.duration_ms < 1000 ? `${item.duration_ms} ms` : `${(item.duration_ms / 1000).toFixed(1)} s`}</span>}
        </div>
        {item.summary && <p className="step-summary">{item.summary}</p>}
        {item.image && (
          <button className="step-shot" onClick={() => onImage(item.image)} aria-label="Enlarge screenshot">
            <img src={`data:${item.image.mime};base64,${item.image.data}`} alt={`Result of ${toolLabel(item.tool)}`} />
          </button>
        )}
        {hasArgs && (
          <details className="step-args">
            <summary>Details</summary>
            <pre><code>{item.tool}{'\n'}{JSON.stringify(item.args, null, 2)}</code></pre>
          </details>
        )}
      </div>
    </li>
  )
}

function Plan({ steps }) {
  if (!steps?.length) return null
  const done = steps.filter((s) => s.status === 'DONE').length
  return (
    <div className="plan">
      <div className="plan-head">Plan <span className="muted">{done} of {steps.length} done</span></div>
      <ol>
        {steps.map((s) => (
          <li key={s.id} className={`plan-${s.status.toLowerCase()}`}>
            <span className="plan-box" aria-hidden>{s.status === 'DONE' ? '✓' : s.status === 'FAILED' ? '✕' : ''}</span>
            {s.task}
          </li>
        ))}
      </ol>
    </div>
  )
}

/** Follow-up actions under a finished run: undo it in Unity, try again, or fix the errors it left. */
function RunActions({ run, isLast, busy, agent }) {
  const [confirming, setConfirming] = useState(false)
  const [state, setState] = useState(null) // { ok, message }
  const r = run.result || {}
  const canUndo = isLast && r.unity_undo && !run.undone
  const canRetry = ['error', 'cancelled', 'step_limit'].includes(run.status)
  const errors = r.new_console_errors || []
  if (!canUndo && !canRetry && !errors.length && !state) return null

  const undo = async () => {
    setConfirming(false)
    try {
      await agent.undo(run.id) // the run then shows "Its changes were undone in Unity."
      setState(null)
    } catch (e) {
      setState({ ok: false, message: e.message })
    }
  }

  return (
    <div className="run-actions">
      {canUndo && (confirming
        ? <>
            <span>Undo everything this request changed in Unity?</span>
            <button className="danger" onClick={undo}>Undo changes</button>
            <button className="quiet" onClick={() => setConfirming(false)}>Keep them</button>
          </>
        : <button className="quiet" disabled={busy} onClick={() => setConfirming(true)}><Undo2 size={14} /> Undo these changes in Unity</button>)}
      {!confirming && canRetry && (
        <button className="quiet" disabled={busy} onClick={() => agent.start(run.goal, run.images || [])}><RotateCcw size={14} /> Try again</button>
      )}
      {!confirming && errors.length > 0 && (
        <button className="quiet" disabled={busy} onClick={() => agent.start(fixGoal(errors))}><Wrench size={14} /> Fix these errors</button>
      )}
      {state && <span className={state.ok ? 'ok' : 'bad'} role="status">{state.message}</span>}
    </div>
  )
}

export const fixGoal = (errors) =>
  'Fix these Unity console errors:\n' +
  errors.slice(0, 5).map((e) => `- ${(e.message || String(e)).split('\n')[0]}`).join('\n')

function Run({ run, onImage, onOpenSettings, isLast, agent }) {
  const r = run.result
  const live = run.status === 'running' || run.status === 'starting'
  return (
    <article className="run">
      <h2 className="run-goal">{run.goal}</h2>
      {run.images?.length > 0 && (
        <div className="attachments">
          {run.images.map((img, i) => (
            <button key={i} className="attachment" onClick={() => onImage(img)} aria-label={`Show reference image ${i + 1}`}>
              <img src={`data:${img.mime};base64,${img.data}`} alt="" />
            </button>
          ))}
        </div>
      )}
      <Plan steps={run.plan} />
      <ul className="steps">
        {run.items.map((item) => item.kind === 'text'
          ? <li key={item.id} className="agent-note">{item.text}</li>
          : <Step key={item.id} item={item} onImage={onImage} />)}
      </ul>
      {live && (
        <p className="thinking"><LoaderCircle className="spin" size={14} /> {run.thinking || STATUS_TEXT[run.status]}</p>
      )}
      {!live && (
        <div className={`result result-${run.status}`}>
          <p className="result-status">{STATUS_TEXT[run.status] || run.status}</p>
          {r?.summary && <p className="result-text">{r.summary}</p>}
          {run.status === 'error' && onOpenSettings && (
            <button className="quiet fix" onClick={onOpenSettings}>Change the AI or its key in Settings</button>
          )}
          {r?.tool_calls > 0 && (
            <p className="result-meta">
              {r.tool_calls} {r.tool_calls === 1 ? 'action' : 'actions'}
              {r.failed_calls ? `, ${r.failed_calls} failed` : ''}{r.seconds != null ? `, ${r.seconds} s` : ''}
              {r.model ? `, ${r.model}` : ''}
            </p>
          )}
          {r?.new_console_errors?.length > 0 && (
            <div className="console-errors">
              <p><AlertTriangle size={14} /> New errors in the Unity Console</p>
              <ul>{r.new_console_errors.map((e, i) => <li key={i}><code>{e.message || String(e)}</code></li>)}</ul>
            </div>
          )}
          {run.undone && <p className="result-meta">Its changes were undone in Unity.</p>}
          <RunActions run={run} isLast={isLast} busy={agent.running} agent={agent} />
        </div>
      )}
    </article>
  )
}

export default function Conversation({ agent, health, onOpenSetup, onOpenSettings, onImage }) {
  const [draft, setDraft] = useState('')
  const [attachments, setAttachments] = useState([])
  const [dragging, setDragging] = useState(false)
  const fileRef = useRef(null)
  const endRef = useRef(null)
  const inputRef = useRef(null)
  const { runs, running } = agent
  const unity = health?.unity?.connected
  const blender = health?.blender?.connected
  const provider = health?.provider

  useEffect(() => { endRef.current?.scrollIntoView({ block: 'end' }) }, [runs])
  useEffect(() => {
    const el = inputRef.current
    if (el) {
      el.style.height = 'auto'
      const full = el.scrollHeight + 2 // + borders: scrollHeight excludes them under border-box
      el.style.height = `${Math.min(full, 200)}px`
      el.style.overflowY = full > 200 ? 'auto' : 'hidden'
    }
  }, [draft])

  const submit = (text = draft) => {
    const goal = text.trim()
    if (!goal || running) return
    agent.start(goal, attachments)
    setDraft('')
    setAttachments([])
  }

  const addFiles = async (files) => {
    const images = [...files].filter((f) => f.type.startsWith('image/'))
    if (!images.length) return false
    const ready = await Promise.all(images.slice(0, MAX_IMAGES).map(toAttachment))
    setAttachments((a) => [...a, ...ready.filter(Boolean)].slice(0, MAX_IMAGES))
    return true
  }

  const suggestions = [
    ...(unity ? SUGGESTIONS.unity : []), ...(blender ? SUGGESTIONS.blender : []), ...(unity && blender ? SUGGESTIONS.both : []),
  ]

  return (
    <section className="conversation" aria-label="Conversation">
      <div className="runs">
        {runs.length === 0 && (
          <div className="empty">
            <h1>What should we build?</h1>
            {suggestions.length > 0 ? (
              <>
                <p>Describe it in plain words. The agent works in your open {unity && blender ? 'Unity project and Blender file' : unity ? 'Unity project' : 'Blender file'}, checks its work, and tells you what it did.</p>
                <div className="suggestions">
                  {suggestions.map((s) => <button key={s} onClick={() => submit(s)} disabled={running}>{s}</button>)}
                </div>
              </>
            ) : (
              <>
                <p>Connect Unity or Blender first. It takes one click per app.</p>
                <button className="primary" onClick={onOpenSetup}>Connect your apps</button>
              </>
            )}
          </div>
        )}
        {runs.map((run, i) => <Run key={run.id} run={run} onImage={onImage} onOpenSettings={onOpenSettings}
          isLast={i === runs.length - 1} agent={agent} />)}
        <div ref={endRef} />
      </div>

      <form className={`composer ${dragging ? 'dragging' : ''}`} onSubmit={(e) => { e.preventDefault(); submit() }}
        onDragOver={(e) => { if (e.dataTransfer.types.includes('Files')) { e.preventDefault(); setDragging(true) } }}
        onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setDragging(false) }}
        onDrop={(e) => { e.preventDefault(); setDragging(false); addFiles(e.dataTransfer.files) }}>
        {attachments.length > 0 && (
          <div className="attachments composer-attachments">
            {attachments.map((img, i) => (
              <span key={i} className="attachment">
                <img src={`data:${img.mime};base64,${img.data}`} alt={`Reference image ${i + 1}`} />
                <button type="button" className="icon remove" onClick={() => setAttachments((a) => a.filter((_, j) => j !== i))}
                  aria-label={`Remove reference image ${i + 1}`}><X size={12} /></button>
              </span>
            ))}
          </div>
        )}
        <textarea
          onPaste={(e) => { if ([...e.clipboardData.files].some((f) => f.type.startsWith('image/'))) { e.preventDefault(); addFiles(e.clipboardData.files) } }}
          ref={inputRef}
          rows={1}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); submit() } }}
          placeholder={running ? 'Working on it… (Esc to stop)' : runs.length ? 'Ask for a change or something new' : 'Describe what you want'}
          aria-label="Goal for the agent"
        />
        <div className="composer-actions">
          <input ref={fileRef} type="file" accept="image/png,image/jpeg,image/webp,image/gif" multiple hidden
            onChange={(e) => { addFiles(e.target.files); e.target.value = '' }} />
          <button type="button" className="icon" onClick={() => fileRef.current.click()} disabled={running || attachments.length >= MAX_IMAGES}
            aria-label="Attach a reference image" title="Attach a reference image (or paste or drop one)"><ImagePlus size={18} /></button>
        {running
          ? <button type="button" className="send stop" onClick={agent.stop} aria-label="Stop"><Square size={16} /></button>
          : <button type="submit" className="send" disabled={!draft.trim()} aria-label="Run"><ArrowUp size={18} /></button>}
        </div>
        <div className="composer-foot">
          {provider && !provider.ready
            ? <button type="button" className="link warn" onClick={onOpenSettings}>{provider.name} needs an API key. Add it in Settings.</button>
            : provider && <button type="button" className="link" onClick={onOpenSettings}>{provider.name}{provider.model ? `, ${provider.model}` : ''}</button>}
          {!agent.connected && <span className="warn">Reconnecting to the app…</span>}
        </div>
      </form>
    </section>
  )
}
