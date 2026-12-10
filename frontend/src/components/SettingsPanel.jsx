import { useState } from 'react'
import { api } from '../api'
import ProviderForm from './ProviderForm'

// Keep a saved value that isn't one of the presets selectable.
const withCurrent = (presets, v) => (presets.includes(v) ? presets : [...presets, v].sort((a, b) => a - b))

export default function SettingsPanel({ settings, onSettingsChanged, onClearConversation, running }) {
  const [error, setError] = useState(null)
  if (!settings) return <p className="muted">Loading…</p>
  const agent = settings.agent
  const watcher = settings.watcher

  const save = async (section, patch) => {
    setError(null)
    try {
      await api(`/api/settings/${section}`, { method: 'POST', body: patch })
      onSettingsChanged()
    } catch (e) { setError(e.message) }
  }

  return (
    <div className="settings">
      <section>
        <h3>AI</h3>
        <ProviderForm settings={settings} onSaved={onSettingsChanged} />
      </section>

      <section>
        <h3>Agent</h3>
        <label className="check">
          <input type="checkbox" checked={agent.allow_code_execution} onChange={(e) => save('agent', { allow_code_execution: e.target.checked })} />
          <span>Let the agent write code
            <small>Allows C# scripts in your Unity project and Python inside Blender. Code runs with your permissions, so keep this off unless you need it.</small></span>
        </label>
        <label className="check">
          <input type="checkbox" checked={agent.use_vision} onChange={(e) => save('agent', { use_vision: e.target.checked })} />
          <span>Send screenshots to the AI
            <small>Lets the agent check its work visually. Turn off for models that can't read images.</small></span>
        </label>
        <label className="field inline">
          <span>Most steps per request</span>
          <input type="number" min="1" max="100" defaultValue={agent.max_steps} key={agent.max_steps}
            onBlur={(e) => save('agent', { max_steps: Number(e.target.value) })} />
        </label>
      </section>

      <section>
        <h3>Live view</h3>
        <label className="field inline">
          <span>Frames per second</span>
          <select value={watcher.fps} onChange={(e) => save('watcher', { fps: Number(e.target.value) })}>
            {withCurrent([0.5, 1, 2, 5, 10], watcher.fps).map((f) => <option key={f} value={f}>{f}</option>)}
          </select>
        </label>
        <label className="field inline">
          <span>Report a change when this much of the view changes</span>
          <select value={watcher.diff_threshold} onChange={(e) => save('watcher', { diff_threshold: Number(e.target.value) })}>
            {withCurrent([1, 2, 4, 8, 15], watcher.diff_threshold).map((f) => <option key={f} value={f}>{f}%</option>)}
          </select>
        </label>
        <label className="check">
          <input type="checkbox" checked={watcher.console_red_alert} onChange={(e) => save('watcher', { console_red_alert: e.target.checked })} />
          <span>Show new Unity console errors</span>
        </label>
        <label className="check">
          <input type="checkbox" checked={watcher.play_mode_detection} onChange={(e) => save('watcher', { play_mode_detection: e.target.checked })} />
          <span>Show when Unity enters or leaves Play mode</span>
        </label>
      </section>

      <section>
        <h3>Conversation</h3>
        <p className="muted">The agent remembers earlier requests in this session so you can say things like "make it bigger".</p>
        <button className="danger" disabled={running} onClick={onClearConversation}>Clear the conversation</button>
      </section>
      {error && <p className="test-result bad" role="alert">{error}</p>}
    </div>
  )
}
