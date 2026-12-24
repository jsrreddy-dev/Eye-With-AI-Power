import { useEffect, useRef, useState } from 'react'

export async function api(path, { method = 'GET', body } = {}) {
  const res = await fetch(path, {
    method,
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  let data = null
  try { data = await res.json() } catch { /* empty body */ }
  if (!res.ok) {
    const d = data?.detail
    throw new Error(typeof d === 'string' ? d : Array.isArray(d) ? d.map((x) => x.msg).join('; ') : `Request failed (${res.status})`)
  }
  return data
}

const wsUrl = (path) => `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}${path}`

/** A WebSocket that reconnects after the backend restarts. Returns [connected, send]. */
export function useSocket(path, onMessage) {
  const [connected, setConnected] = useState(false)
  const wsRef = useRef(null)
  const handler = useRef(onMessage)
  handler.current = onMessage

  useEffect(() => {
    let closed = false
    let delay = 500
    let timer
    const open = () => {
      const ws = new WebSocket(wsUrl(path))
      wsRef.current = ws
      ws.onopen = () => { setConnected(true); delay = 500 }
      ws.onmessage = (e) => { try { handler.current(JSON.parse(e.data)) } catch (err) { console.error(err) } }
      ws.onclose = () => {
        setConnected(false)
        if (!closed) timer = setTimeout(open, (delay = Math.min(delay * 2, 5000)))
      }
    }
    open()
    return () => { closed = true; clearTimeout(timer); wsRef.current?.close() }
  }, [path])

  const send = (msg) => { if (wsRef.current?.readyState === 1) wsRef.current.send(JSON.stringify(msg)) }
  return [connected, send]
}

/** "Unity_CreateGameObject" -> "Create game object" */
export function toolLabel(name = '') {
  if (name === 'eye_blender_to_unity') return 'Blender to Unity'
  const bare = name.replace(/^(Unity_|blender_|eye_)/, '')
  const words = bare.replace(/_/g, ' ').replace(/([a-z])([A-Z])/g, '$1 $2').toLowerCase().trim()
  return words.charAt(0).toUpperCase() + words.slice(1)
}

export const toolEngine = (name = '') =>
  name.startsWith('Unity_') ? 'unity' : name.startsWith('blender_') ? 'blender' : 'eye'
