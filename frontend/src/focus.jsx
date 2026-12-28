import { useCallback, useEffect, useState } from 'react'
import { Pause, Play, Square, Timer } from 'lucide-react'
import { api, displayDate } from './data'
import { ErrorNotice } from './forms'

function formatClock(totalSeconds) {
  const safe = Math.max(0, Math.floor(totalSeconds))
  const mins = Math.floor(safe / 60)
  const secs = safe % 60
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`
}

export function FocusMode({ tasks }) {
  const pendingTasks = tasks.filter(t => t.status === 'pending')
  const [mode, setMode] = useState('focus')
  const [minutes, setMinutes] = useState(25)
  const [taskId, setTaskId] = useState('')
  const [active, setActive] = useState(null)
  const [sessions, setSessions] = useState([])
  const [elapsed, setElapsed] = useState(0)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    setError('')
    try {
      const [activeRow, historyRows] = await Promise.all([
        api('/focus/active'),
        api('/focus/sessions'),
      ])
      setActive(activeRow)
      setElapsed(activeRow?.computed_elapsed_seconds ?? 0)
      setSessions(historyRows || [])
    } catch (failure) {
      setError(failure.message)
    }
  }, [])

  useEffect(() => { void load() }, [load])

  useEffect(() => {
    if (!active || active.status !== 'running') return
    const baseElapsed = active.computed_elapsed_seconds ?? active.elapsed_active_seconds ?? 0
    const anchor = Date.now()
    const timer = setInterval(() => {
      const current = baseElapsed + Math.floor((Date.now() - anchor) / 1000)
      setElapsed(current)
    }, 1000)
    return () => clearInterval(timer)
  }, [active])

  function selectMode(nextMode) {
    setMode(nextMode)
    setMinutes(nextMode === 'break' ? 5 : 25)
  }

  async function start() {
    setBusy('start')
    setError('')
    try {
      const created = await api('/focus/sessions', 'POST', {
        task_id: taskId || null,
        mode,
        duration_minutes: Math.max(1, Math.min(180, Number(minutes) || 25)),
      })
      setActive(created)
      setElapsed(created.computed_elapsed_seconds ?? 0)
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy('')
    }
  }

  async function action(kind) {
    if (!active) return
    setBusy(kind)
    setError('')
    try {
      const updated = await api(`/focus/sessions/${active.id}/${kind}`, 'POST')
      if (kind === 'end') {
        setActive(null)
        setElapsed(0)
        await load()
      } else {
        setActive(updated)
        setElapsed(updated.computed_elapsed_seconds ?? 0)
      }
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy('')
    }
  }

  const targetSeconds = active?.target_seconds ?? Math.max(60, (Number(minutes) || 25) * 60)
  const remaining = Math.max(0, targetSeconds - elapsed)
  const progressPct = Math.min(100, targetSeconds > 0 ? Math.round((elapsed / targetSeconds) * 100) : 0)

  return <div className="page-stack">
    <header className="page-heading">
      <div>
        <h1>Focus mode</h1>
        <p>Distraction-free timer persisted across refreshes. Paused time is excluded; ending a session never marks a task complete automatically.</p>
      </div>
    </header>

    <ErrorNotice message={error} />

    <section className="panel focus-card stack" aria-label="Focus timer">
      {!active ? (
        <>
          <div className="view-tabs" role="tablist" aria-label="Session mode">
            <button type="button" role="tab" aria-selected={mode === 'focus'} className={mode === 'focus' ? 'active' : ''} onClick={() => selectMode('focus')}>Focus (25m)</button>
            <button type="button" role="tab" aria-selected={mode === 'break'} className={mode === 'break' ? 'active' : ''} onClick={() => selectMode('break')}>Break (5m)</button>
          </div>
          <div className="focus-clock tabular">{formatClock((Number(minutes) || 25) * 60)}</div>
          <div className="fields">
            <label>Link to pending task <span className="muted">(optional)</span>
              <select value={taskId} onChange={e => setTaskId(e.target.value)}>
                <option value="">No specific task</option>
                {pendingTasks.map(t => (
                  <option key={t.id} value={t.id}>{t.title} ({t.estimated_minutes}m)</option>
                ))}
              </select>
            </label>
            <label>Duration (minutes)
              <input type="number" min={1} max={180} value={minutes} onChange={e => setMinutes(e.target.value)} />
            </label>
          </div>
          <div className="actions">
            <button type="button" className="button primary" disabled={!!busy} onClick={start}>
              <Play size={16} />{busy === 'start' ? 'Starting…' : `Start ${mode}`}
            </button>
          </div>
        </>
      ) : (
        <>
          <div className="section-title">
            <span className={`pill ${active.status === 'running' ? 'status-approved' : 'status-pending'}`}>
              <Timer size={13} /> {active.mode} · {active.status}
            </span>
            <small className="muted tabular">Elapsed active: {formatClock(elapsed)}</small>
          </div>
          {active.task_title && <h3>{active.task_title}</h3>}
          <div className="focus-clock tabular" role="timer" aria-live="off">{formatClock(remaining)}</div>
          <progress value={progressPct} max={100} aria-label="Session progress" />
          <div className="actions">
            {active.status === 'running' ? (
              <button type="button" className="button secondary" disabled={!!busy} onClick={() => action('pause')}>
                <Pause size={16} />{busy === 'pause' ? 'Pausing…' : 'Pause'}
              </button>
            ) : (
              <button type="button" className="button primary" disabled={!!busy} onClick={() => action('resume')}>
                <Play size={16} />{busy === 'resume' ? 'Resuming…' : 'Resume'}
              </button>
            )}
            <button type="button" className="button danger" disabled={!!busy} onClick={() => action('end')}>
              <Square size={15} />{busy === 'end' ? 'Ending…' : 'End session'}
            </button>
          </div>
        </>
      )}
    </section>

    <section className="panel stack">
      <h3>Recent sessions</h3>
      {sessions.length ? (
        <ul className="proposal-list">
          {sessions.slice(0, 8).map(s => (
            <li key={s.id}>
              <div className="proposal-move">
                <strong>{s.task_title || `${s.mode[0].toUpperCase() + s.mode.slice(1)} session`}</strong>
                <span className={`pill status-${s.status === 'completed' ? 'approved' : s.status === 'ended' ? 'rejected' : 'pending'}`}>{s.status}</span>
              </div>
              <small className="muted tabular">
                {displayDate(String(s.started_at).slice(0, 10))} · {Math.floor((s.elapsed_active_seconds || 0) / 60)}m {(s.elapsed_active_seconds || 0) % 60}s active
              </small>
            </li>
          ))}
        </ul>
      ) : <p className="muted">No focus sessions recorded yet.</p>}
    </section>
  </div>
}
