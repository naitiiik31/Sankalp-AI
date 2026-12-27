import { useEffect, useState } from 'react'
import { ArrowRight, CalendarClock, Check, History, RefreshCw, X } from 'lucide-react'
import { api, displayDate } from './data'
import { ErrorNotice } from './forms'

export function ProposalCard({ proposal, onUpdated, onRegenerate, busyExternal = false }) {
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const changes = proposal.changes || []
  const unscheduled = proposal.unscheduled || []
  const capacity = proposal.day_capacity || []
  const pending = proposal.status === 'pending'

  async function decide(kind) {
    setBusy(kind)
    setError('')
    try {
      const result = await api(`/schedule/${proposal.id}/${kind}`, 'POST')
      if (onUpdated) await onUpdated(kind === 'approve' ? { ...proposal, status: 'approved', ...result } : result)
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy('')
    }
  }

  return <div className="proposal-card panel stack">
    <div className="section-title">
      <div>
        <strong>Recovery proposal v{proposal.version ?? 1}</strong>
        <span className={`pill status-${proposal.status}`}>{proposal.status}</span>
      </div>
      {proposal.tomorrow_minutes !== null && proposal.tomorrow_minutes !== undefined && (
        <small className="muted">Tomorrow limit: {proposal.tomorrow_minutes} min</small>
      )}
    </div>
    {proposal.reason && <p className="muted">Reason: {proposal.reason}</p>}

    {changes.length > 0 ? <div className="stack">
      <small><strong>Proposed moves ({changes.length})</strong></small>
      <ul className="proposal-list">
        {changes.map(item => <li key={item.task_id}>
          <div className="proposal-move">
            <strong>{item.title}</strong>
            <span className="pill-row">
              <span className={`pill ${item.priority}`}>{item.priority}</span>
              <span>{item.estimated_minutes} min</span>
            </span>
          </div>
          <div className="proposal-dates">
            <span>{displayDate(item.from_date)}</span>
            <ArrowRight size={14} />
            <strong>{displayDate(item.to_date)}</strong>
          </div>
          <small className="muted">{item.reason}</small>
        </li>)}
      </ul>
    </div> : <p className="muted">No missed tasks could be moved into your available capacity.</p>}

    {capacity.length > 0 && <div className="stack">
      <small><strong>Day capacity</strong></small>
      <div className="capacity-grid">
        {capacity.map(day => <div className="capacity-chip" key={day.date}>
          <strong>{displayDate(day.date)}</strong>
          <span>{day.booked_before} → {day.booked_after} / {day.limit} min</span>
          {day.is_rest_day && <small className="muted">Rest day</small>}
        </div>)}
      </div>
    </div>}

    {unscheduled.length > 0 && <div className="stack unscheduled-box">
      <small><strong>Could not schedule ({unscheduled.length})</strong></small>
      <ul className="proposal-list">
        {unscheduled.map(item => <li key={item.task_id}>
          <strong>{item.title}</strong> ({item.estimated_minutes} min{item.due_date ? ` · due ${displayDate(item.due_date)}` : ''})
          <small className="muted">{item.reason}</small>
        </li>)}
      </ul>
    </div>}

    <ErrorNotice message={error} />

    {pending && <div className="actions">
      <button type="button" className="button primary" disabled={!!busy || busyExternal} onClick={() => decide('approve')}>
        <Check size={16} />{busy === 'approve' ? 'Applying…' : 'Approve changes'}
      </button>
      <button type="button" className="button secondary" disabled={!!busy || busyExternal} onClick={() => decide('reject')}>
        <X size={16} />{busy === 'reject' ? 'Rejecting…' : 'Reject'}
      </button>
      {onRegenerate && <button type="button" className="text-button" disabled={!!busy || busyExternal} onClick={onRegenerate}>
        <RefreshCw size={15} />Regenerate
      </button>}
    </div>}
    {proposal.status === 'approved' && <p className="notice" role="status">Approved and saved to your planner.</p>}
    {proposal.status === 'rejected' && <p className="muted" role="status">Rejected — no tasks were changed.</p>}
  </div>
}

export function RecoveryPanel({ tasks, profile, today, onApplied }) {
  const overdue = tasks.filter(t => t.status === 'pending' && t.scheduled_date < today)
  const [open, setOpen] = useState(false)
  const [reason, setReason] = useState('')
  const [tomorrowMinutes, setTomorrowMinutes] = useState(String(profile.daily_minutes))
  const [proposal, setProposal] = useState(null)
  const [history, setHistory] = useState([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!open) return
    api('/schedule/history').then(rows => setHistory(rows || [])).catch(() => {})
  }, [open, proposal?.status])

  async function generate(event) {
    event?.preventDefault?.()
    setBusy(true)
    setError('')
    try {
      const tm = tomorrowMinutes === '' ? null : Math.max(0, Math.min(720, Number(tomorrowMinutes)))
      await api('/check-ins', 'POST', {
        check_in_date: today,
        missed_task_ids: overdue.map(t => t.id),
        reason: reason.trim(),
        tomorrow_minutes: tm,
      })
      const next = await api('/schedule/propose', 'POST', {
        reason: reason.trim(),
        tomorrow_minutes: tm,
      })
      setProposal(next)
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy(false)
    }
  }

  return <section className="panel stack recovery-panel">
    <div className="section-title">
      <div>
        <h2><CalendarClock size={19} /> Recovery check-in</h2>
        <p className="muted">
          {overdue.length
            ? `${overdue.length} overdue task${overdue.length === 1 ? '' : 's'} ready to reschedule safely.`
            : 'No overdue tasks right now.'}
        </p>
      </div>
      <button type="button" className={`button ${overdue.length ? 'primary' : 'secondary'}`} onClick={() => setOpen(!open)}>
        {open ? 'Hide' : overdue.length ? 'Recover missed tasks' : 'Check in'}
      </button>
    </div>

    {open && <div className="stack">
      <form className="stack" onSubmit={generate}>
        <div className="form-grid">
          <label>Why were tasks missed? (optional)
            <input type="text" maxLength={500} value={reason} placeholder="e.g. Travelled for 3 days"
              onChange={event => setReason(event.target.value)} />
          </label>
          <label>Tomorrow’s available minutes
            <input type="number" min={0} max={720} value={tomorrowMinutes}
              onChange={event => setTomorrowMinutes(event.target.value)} />
          </label>
        </div>
        <div className="actions">
          <button className="button primary" disabled={busy}>
            <CalendarClock size={16} />{busy ? 'Building plan…' : 'Propose recovery'}
          </button>
        </div>
      </form>
      <ErrorNotice message={error} />
      {proposal && <ProposalCard
        proposal={proposal}
        busyExternal={busy}
        onRegenerate={generate}
        onUpdated={async updated => {
          setProposal(updated)
          if (updated.status === 'approved' && onApplied) await onApplied()
        }}
      />}
      {history.length > 0 && <div className="stack">
        <small><strong><History size={14} /> Recent schedule changes</strong></small>
        <ul className="proposal-list">
          {history.slice(0, 5).map(row => <li key={row.id}>
            <strong>{row.task_title}</strong>: {displayDate(row.from_date)} <ArrowRight size={13} /> {displayDate(row.to_date)}
            {row.reason && <small className="muted"> · {row.reason}</small>}
          </li>)}
        </ul>
      </div>}
    </div>}
  </section>
}
