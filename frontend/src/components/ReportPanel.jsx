import { useEffect, useState } from 'react'
import { api } from '../api'

const TABS = [['run_summary.md', 'Summary'], ['task_checklist.md', 'Checklist'], ['execution_log.md', 'Every action']]

/** Just enough Markdown for the run reports: headings, lists, code blocks, bold and inline code. */
function inline(text) {
  return text.split(/(`[^`]+`|\*\*[^*]+\*\*)/g).map((part, i) =>
    part.startsWith('`') ? <code key={i}>{part.slice(1, -1)}</code>
      : part.startsWith('**') ? <strong key={i}>{part.slice(2, -2)}</strong> : part)
}

function Markdown({ source }) {
  const out = []
  const lines = source.split('\n')
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]
    if (line.startsWith('```')) {
      const code = []
      while (++i < lines.length && !lines[i].startsWith('```')) code.push(lines[i])
      out.push(<pre key={i}><code>{code.join('\n')}</code></pre>)
    } else if (/^#{1,3} /.test(line)) {
      const level = line.match(/^#+/)[0].length
      const Tag = `h${level + 1}`
      out.push(<Tag key={i}>{inline(line.replace(/^#+ /, ''))}</Tag>)
    } else if (line.startsWith('- ')) {
      const items = []
      for (; i < lines.length && lines[i].startsWith('- '); i++) items.push(<li key={i}>{inline(lines[i].slice(2))}</li>)
      i--
      out.push(<ul key={`u${i}`}>{items}</ul>)
    } else if (line.trim()) {
      out.push(<p key={i}>{inline(line.replace(/^> /, ''))}</p>)
    }
  }
  return <div className="markdown">{out}</div>
}

export default function ReportPanel({ refreshKey }) {
  const [tab, setTab] = useState(TABS[0][0])
  const [files, setFiles] = useState({})
  useEffect(() => { api('/api/artifacts').then(setFiles).catch(() => {}) }, [refreshKey])
  const text = files[tab]
  return (
    <section className="report" aria-label="Report of the last run">
      <div className="tabs small-tabs" role="tablist">
        {TABS.map(([file, label]) => (
          <button key={file} role="tab" aria-selected={tab === file} className={tab === file ? 'active' : ''} onClick={() => setTab(file)}>{label}</button>
        ))}
      </div>
      <div className="report-body">
        {text ? <Markdown source={text} /> : <p className="muted">Reports of the last request appear here once the agent has run.</p>}
      </div>
    </section>
  )
}
