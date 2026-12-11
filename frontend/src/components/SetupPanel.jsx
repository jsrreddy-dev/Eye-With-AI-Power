import { useEffect, useState } from 'react'
import { Check, FolderOpen, LoaderCircle, X } from 'lucide-react'
import { api } from '../api'
import ProviderForm from './ProviderForm'

function Result({ r }) {
  if (!r) return null
  return <p className={`test-result ${r.success ? 'ok' : 'bad'}`} role="status">{r.success ? <Check size={14} /> : <X size={14} />} {r.message}</p>
}

function UnityStep({ health }) {
  const [data, setData] = useState(null)
  const [busy, setBusy] = useState(null)
  const [result, setResult] = useState(null)
  const [path, setPath] = useState('')

  const load = () => api('/api/wizard/unity/projects').then(setData).catch((e) => setResult({ success: false, message: e.message }))
  useEffect(() => { load() }, [])

  const install = async (projectPath) => {
    setBusy(projectPath); setResult(null)
    try {
      setResult(await api('/api/wizard/unity/install', { method: 'POST', body: { project_path: projectPath } }))
      load()
    } catch (e) { setResult({ success: false, message: e.message }) } finally { setBusy(null) }
  }
  const test = async () => {
    setBusy('test')
    try { setResult(await api('/api/wizard/test-unity', { method: 'POST' })) } finally { setBusy(null) }
  }

  const u = health?.unity
  const editors = data?.editors || []
  return (
    <>
      <p className="step-status">
        {u?.connected
          ? <><span className="dot ok" /> Connected to {u.project_info?.projectName} in Unity {u.project_info?.unityVersion}{u.bridge_outdated ? '. Its bridge is out of date: press Update below.' : '.'}</>
          : <><span className="dot" /> Not connected. {editors.length ? `Found Unity ${editors.map((e) => e.version).join(', ')}.` : 'No Unity install found yet.'}</>}
      </p>
      <p className="muted">Add the bridge to a project, then switch to Unity: it compiles for a few seconds and connects by itself. Works with Unity 2019.4 and newer, including Unity 6.</p>
      {data === null ? <p className="muted"><LoaderCircle size={14} className="spin" /> Looking for your projects…</p> : (
        <ul className="project-list">
          {data.projects.length === 0 && <li className="muted">No projects found in Unity Hub. Enter a project folder below.</li>}
          {data.projects.slice(0, 12).map((p) => (
            <li key={p.path}>
              <div>
                <strong>{p.title}</strong>
                <span className="muted small">{[p.version && `Unity ${p.version}`, p.is_open && 'open now'].filter(Boolean).join(', ')}</span>
                <span className="path">{p.path}</span>
              </div>
              {p.bridge_installed && !p.bridge_outdated
                ? <span className="installed"><Check size={14} /> Installed</span>
                : <button onClick={() => install(p.path)} disabled={!!busy}>
                    {busy === p.path ? <LoaderCircle size={14} className="spin" /> : null}{p.bridge_outdated ? 'Update' : 'Install'}
                  </button>}
            </li>
          ))}
        </ul>
      )}
      <form className="row" onSubmit={(e) => { e.preventDefault(); if (path.trim()) install(path.trim()) }}>
        <label className="field grow">
          <span>Another project folder</span>
          <input value={path} onChange={(e) => setPath(e.target.value)} placeholder="D:\Games\MyProject" />
        </label>
        <button type="submit" disabled={!path.trim() || !!busy}><FolderOpen size={14} /> Install</button>
      </form>
      <div className="row">
        <button onClick={test} disabled={!!busy}>{busy === 'test' ? <LoaderCircle size={14} className="spin" /> : null}Test the connection</button>
      </div>
      <Result r={result} />
    </>
  )
}

function BlenderStep({ health }) {
  const [busy, setBusy] = useState(null)
  const [result, setResult] = useState(null)
  const b = health?.blender
  const versions = b?.detection?.installed_versions || []
  const installs = b?.detection?.addon_installs || []

  const run = async (what, path) => {
    setBusy(what); setResult(null)
    try {
      const r = await api(path, { method: 'POST' })
      setResult(what === 'install' ? { success: true, message: r.message } : r)
    } catch (e) { setResult({ success: false, message: e.message }) } finally { setBusy(null) }
  }

  return (
    <>
      <p className="step-status">
        {b?.connected
          ? <><span className="dot ok" /> Connected to Blender {b.blender_info?.blender_version}{b.addon_outdated ? '. Its add-on is out of date: press Update and restart Blender.' : '.'}</>
          : <><span className="dot" /> Not connected. {versions.length ? `Found Blender ${versions.map((v) => v.version + (v.store ? ' (Microsoft Store)' : '')).join(', ')}.` : 'No Blender install found yet.'}</>}
      </p>
      <p className="muted">Installs a small add-on that starts with Blender (2.80 and newer, including the Microsoft Store version). Nothing in your preferences changes. If Blender is open, restart it once.</p>
      <div className="row">
        <button className="primary" onClick={() => run('install', '/api/wizard/blender/install')} disabled={!!busy || !versions.length}>
          {busy === 'install' ? <LoaderCircle size={14} className="spin" /> : null}{installs.some((i) => i.outdated) ? 'Update the add-on' : installs.length ? 'Reinstall the add-on' : 'Install the add-on'}
        </button>
        <button onClick={() => run('test', '/api/wizard/test-blender')} disabled={!!busy}>
          {busy === 'test' ? <LoaderCircle size={14} className="spin" /> : null}Test the connection
        </button>
      </div>
      <Result r={result} />
    </>
  )
}

export default function SetupPanel({ health, settings, onSettingsChanged }) {
  return (
    <div className="setup">
      <p className="lede">Three steps. Do the ones for the apps you use; you can come back here any time.</p>
      <ol className="setup-steps">
        <li>
          <h3>Choose the AI</h3>
          {settings ? <ProviderForm settings={settings} onSaved={onSettingsChanged} /> : <p className="muted">Loading…</p>}
        </li>
        <li>
          <h3>Connect Unity</h3>
          <UnityStep health={health} />
        </li>
        <li>
          <h3>Connect Blender</h3>
          <BlenderStep health={health} />
        </li>
      </ol>
    </div>
  )
}
