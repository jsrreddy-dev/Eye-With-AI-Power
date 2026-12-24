import { useEffect, useRef, useState } from 'react'
import { Check, ExternalLink, LoaderCircle, X } from 'lucide-react'
import { api } from '../api'

/** Pick the AI that drives the agent, enter its key, choose a model, and test it. */
export default function ProviderForm({ settings, onSaved }) {
  const providers = settings?.providers || {}
  const [selected, setSelected] = useState(settings?.active_provider || 'offline')
  const p = providers[selected] || {}
  const [key, setKey] = useState('')
  const [baseUrl, setBaseUrl] = useState(p.base_url || '')
  const [model, setModel] = useState(p.model || '')
  const [models, setModels] = useState([])
  const [busy, setBusy] = useState(null)
  const [search, setSearch] = useState('')
  const [result, setResult] = useState(null)
  const list = useRef(null)

  useEffect(() => { // next frame: the dialog around this form isn't open yet
    requestAnimationFrame(() => list.current?.querySelector(':checked')?.scrollIntoView({ block: 'nearest' }))
  }, [])

  useEffect(() => {
    setKey(''); setBaseUrl(p.base_url || ''); setModel(p.model || ''); setResult(null); setModels([])
    let current = true
    api(`/api/providers/${selected}/models`).then((d) => {
      if (!current) return
      setModels(d.models)
      if (!p.model) setModel((m) => m || d.models[0]?.id || '') // local servers: start with one that is installed
    }).catch(() => {})
    return () => { current = false }
  }, [selected]) // eslint-disable-line react-hooks/exhaustive-deps

  const save = async () => {
    await api('/api/providers/update', { method: 'POST', body: {
      provider_id: selected, model, base_url: baseUrl, ...(key ? { api_key: key } : {}) } })
    await api('/api/providers/active', { method: 'POST', body: { provider_id: selected } })
    setKey('')
    onSaved?.()
  }

  const saveAndTest = async () => {
    setBusy('test'); setResult(null)
    try {
      await save()
      setResult(await api(`/api/providers/test/${selected}`, { method: 'POST' }))
      api(`/api/providers/${selected}/models`).then((d) => setModels(d.models)).catch(() => {})
    } catch (e) {
      setResult({ success: false, message: e.message })
    } finally { setBusy(null) }
  }

  const ids = [...Object.keys(providers).filter((id) => id !== 'offline'), 'offline'].filter((id) => providers[id])
  const shown = ids.filter((id) => providers[id].name.toLowerCase().includes(search.trim().toLowerCase()))
  const editableUrl = selected === 'custom' || p.is_local

  return (
    <div className="provider-form">
      <div className="provider-picker">
      <input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search providers" aria-label="Search providers" />
      <div className="provider-list" ref={list} role="radiogroup" aria-label="AI provider">
        {shown.map((id) => {
          const info = providers[id]
          return (
            <label key={id} className={`provider-option ${selected === id ? 'selected' : ''}`}>
              <input type="radio" name="provider" checked={selected === id} onChange={() => setSelected(id)} />
              <span className="provider-name">{info.name}</span>
              <span className="provider-note">
                {id === settings.active_provider ? 'In use' : info.is_local ? 'Runs on this PC' : info.has_key ? 'Key saved' : info.needs_key ? 'Needs a key' : ''}
              </span>
            </label>
          )
        })}
        {!shown.length && <p className="muted small">Not listed? Clear the search and pick "Any other (OpenAI-compatible)".</p>}
      </div>
      </div>

      <div className="provider-detail">
        {selected === 'offline' ? (
          <p className="muted">Works without an AI: it turns simple requests ("a red cube with physics") into fixed steps. Good for trying the app; pick a real AI for anything else.</p>
        ) : (
          <>
            {(p.needs_key || selected === 'custom') && (
              <label className="field">
                <span>API key {p.key_url && <a href={p.key_url} target="_blank" rel="noreferrer">Get a key <ExternalLink size={12} /></a>}</span>
                <input type="password" autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)}
                  placeholder={p.has_key ? `Saved (${p.api_key_masked}). Type to replace it.` : 'Paste your key'} />
              </label>
            )}
            {editableUrl && (
              <label className="field">
                <span>Server address</span>
                <input value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} placeholder={selected === 'custom' ? 'https://example.com/v1' : 'http://localhost:11434/v1'} />
              </label>
            )}
            <label className="field">
              <span>Model</span>
              <input list={`models-${selected}`} value={model} onChange={(e) => setModel(e.target.value)} placeholder="Pick or type a model name" />
              <datalist id={`models-${selected}`}>{models.map((m) => <option key={m.id} value={m.id} />)}</datalist>
            </label>
            {selected !== 'anthropic' && !model && <p className="muted small">Save your key first; the models you can use are then listed here.</p>}
            {selected === 'anthropic' && <p className="muted small">If Claude declines a request, it automatically retries on a fallback Claude model.</p>}
          </>
        )}
        <div className="row">
          <button className="primary" onClick={saveAndTest} disabled={busy === 'test'}>
            {busy === 'test' ? <><LoaderCircle size={14} className="spin" /> Testing…</> : selected === 'offline' ? 'Use the offline planner' : 'Save and test'}
          </button>
        </div>
        {result && (
          <p className={`test-result ${result.success ? 'ok' : 'bad'}`} role="status">
            {result.success ? <Check size={14} /> : <X size={14} />} {result.message}
          </p>
        )}
      </div>
    </div>
  )
}
