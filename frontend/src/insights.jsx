import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { AlertCircle, ArrowRight, BarChart3, CheckCircle2, Flame, History, Info, RefreshCw, Timer } from 'lucide-react'
import { completionFillPercentage } from './chart'
import { api, displayDate } from './data'
import { ErrorNotice } from './forms'

function BreakdownList({ title, rows, emptyText }) {
  return <section className="panel stack">
    <h3>{title}</h3>
    {rows?.length ? (
      <ul className="insight-bars">
        {rows.map(row => (
          <li key={row.label}>
            <div className="insight-bar-head">
              <strong>{row.label}</strong>
              <span className="tabular muted">
                {row.overdue} / {row.due} overdue ({row.overdue_rate_pct ?? 0}%)
              </span>
            </div>
            <progress value={row.overdue} max={row.due || 1} aria-label={`${row.label} overdue rate`} />
          </li>
        ))}
      </ul>
    ) : <p className="muted">{emptyText}</p>}
  </section>
}

export function Insights() {
  const [days, setDays] = useState(14)
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      setData(await api(`/insights?days=${days}`))
    } catch (failure) {
      setError(failure.message)
    } finally {
      setLoading(false)
    }
  }, [days])

  useEffect(() => { void load() }, [load])

  const summary = data?.summary
  const patterns = data?.patterns
  const daily = data?.daily || []
  const recentChanges = data?.recent_schedule_changes || []
  const recentCheckIns = data?.recent_check_ins || []

  return <div className="page-stack">
    <header className="page-heading">
      <div>
        <h1>Insights</h1>
        <p>Evidence-based progress and overdue patterns computed strictly from your saved tasks and check-ins.</p>
      </div>
      <div className="actions">
        <div className="view-tabs" role="tablist" aria-label="Analytics window">
          {[7, 14, 30].map(win => (
            <button key={win} type="button" role="tab" aria-selected={days === win}
              className={days === win ? 'active' : ''} onClick={() => setDays(win)}>
              {win}d
            </button>
          ))}
        </div>
        <button type="button" className="button secondary" disabled={loading} onClick={load}>
          <RefreshCw size={15} className={loading ? 'spin' : ''} /> Refresh
        </button>
      </div>
    </header>

    <ErrorNotice message={error} />

    {loading && !data && <p className="muted" role="status">Loading insights…</p>}

    {data && <>
      <div className="stats">
        <div className="panel stat">
          <span className="tile-icon"><CheckCircle2 size={19} /></span>
          <div>
            <p>Completion rate</p>
            <strong>{summary.completion_rate_pct !== null ? `${summary.completion_rate_pct}%` : 'No data'}</strong>
          </div>
        </div>
        <div className="panel stat">
          <span className="tile-icon"><Flame size={19} /></span>
          <div>
            <p>Streak</p>
            <strong>{summary.streak_days}d</strong>
          </div>
        </div>
        <div className={`panel stat ${summary.overdue_count > 0 ? 'alert' : ''}`}>
          <span className="tile-icon"><AlertCircle size={19} /></span>
          <div>
            <p>Overdue now</p>
            <strong>{summary.overdue_count}</strong>
          </div>
        </div>
        <div className="panel stat">
          <span className="tile-icon"><Timer size={19} /></span>
          <div>
            <p>Completed time</p>
            <strong>{summary.completed_minutes}m</strong>
          </div>
        </div>
      </div>

      <section className="panel stack" aria-label="Daily completion trend">
        <div className="section-title">
          <div>
            <h3><BarChart3 size={17} /> Completed vs scheduled ({data.period.days} days)</h3>
            <p className="muted">{displayDate(data.period.start)} – {displayDate(data.period.end)} · {summary.total_completed} / {summary.total_scheduled} tasks total</p>
          </div>
          <Link to="/planner">Open planner <ArrowRight size={14} /></Link>
        </div>
        <div className="insight-daily-scroll">
          <div className="week-chart insight-daily-grid" style={{ gridTemplateColumns: `repeat(${daily.length}, minmax(34px, 1fr))` }}>
            {daily.map(day => {
              const pct = completionFillPercentage(day.completed_count, day.scheduled_count)
              return <div className="week-col" key={day.date}
                title={`${day.date}: ${day.completed_count}/${day.scheduled_count} tasks (${day.completed_minutes}/${day.scheduled_minutes} min)`}>
                <span className="week-count">{day.completed_count}/{day.scheduled_count}</span>
                <div className="week-bar-track">
                  <div className="week-bar-fill" style={{ height: `${pct}%` }} />
                </div>
                <span className="week-label">{displayDate(day.date, { day: 'numeric' })}</span>
              </div>
            })}
          </div>
        </div>
      </section>

      <section className="panel stack">
        <div className="section-title">
          <h2>Procrastination patterns</h2>
          <small className="muted tabular">
            {patterns.due_tasks_count} due task(s) across {patterns.distinct_due_days} day(s)
          </small>
        </div>
        {!patterns.sufficient_data ? (
          <p className="notice" role="status">
            <Info size={15} style={{ display: 'inline', verticalAlign: '-3px', marginRight: 6 }} />
            {patterns.message}
          </p>
        ) : (
          <ul className="proposal-list">
            {patterns.suggestions.map((text, idx) => <li key={idx}>{text}</li>)}
          </ul>
        )}
      </section>

      <div className="dashboard-grid">
        <BreakdownList title="Overdue rate by goal" rows={patterns.by_goal} emptyText="No due tasks yet." />
        <BreakdownList title="Overdue rate by priority" rows={patterns.by_priority} emptyText="No due tasks yet." />
      </div>
      <BreakdownList title="Overdue rate by weekday" rows={patterns.by_weekday} emptyText="No due tasks yet." />

      <div className="dashboard-grid">
        <section className="panel stack">
          <h3>Recurring missed tasks</h3>
          {patterns.recurring_missed.length ? (
            <ul className="proposal-list">
              {patterns.recurring_missed.map(item => (
                <li key={item.title} className="proposal-move">
                  <strong>{item.title}</strong>
                  <span className="pill overdue">{item.count}× missed</span>
                </li>
              ))}
            </ul>
          ) : <p className="muted">No recurring missed tasks recorded yet.</p>}
        </section>

        <section className="panel stack">
          <h3>Reported reasons (check-ins)</h3>
          {patterns.reported_reasons.length ? (
            <ul className="proposal-list">
              {patterns.reported_reasons.map(item => (
                <li key={item.reason} className="proposal-move">
                  <span>{item.reason}</span>
                  <span className="pill">{item.count}×</span>
                </li>
              ))}
            </ul>
          ) : <p className="muted">No check-in reasons logged yet.</p>}
        </section>
      </div>

      <div className="dashboard-grid">
        <section className="panel stack">
          <h3><History size={16} style={{ display: 'inline', verticalAlign: '-3px', marginRight: 6 }} /> Recent schedule changes</h3>
          {recentChanges.length ? (
            <ul className="proposal-list">
              {recentChanges.slice(0, 6).map(row => (
                <li key={row.id}>
                  <strong>{row.task_title}</strong>
                  <small className="muted">{displayDate(row.from_date)} → {displayDate(row.to_date)}{row.reason ? ` · ${row.reason}` : ''}</small>
                </li>
              ))}
            </ul>
          ) : <p className="muted">No schedule changes applied yet.</p>}
        </section>

        <section className="panel stack">
          <h3>Recent check-ins</h3>
          {recentCheckIns.length ? (
            <ul className="proposal-list">
              {recentCheckIns.slice(0, 6).map(ci => (
                <li key={ci.id}>
                  <div className="proposal-move">
                    <strong>{displayDate(ci.check_in_date)}</strong>
                    <span className="pill">{(ci.missed_task_ids || []).length} missed</span>
                  </div>
                  {ci.reason && <small className="muted">{ci.reason}</small>}
                </li>
              ))}
            </ul>
          ) : <p className="muted">No check-ins logged yet.</p>}
        </section>
      </div>
    </>}
  </div>
}
