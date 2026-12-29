import { useEffect, useState } from 'react'
import { Award, CheckCircle2, Flame, Sparkles, Trophy, X } from 'lucide-react'
import { api } from './data'

const COMPLETION_MESSAGES = [
  'One more step towards your goal!',
  'You kept your promise today. Great work!',
  'Small progress, big momentum.',
  'Consistency is built one task at a time.',
  'Nice finish — keep the rhythm steady.',
  'Progress over perfection. Well done!',
]

let lastIdx = -1
export function pickCompletionMessage() {
  let idx = Math.floor(Math.random() * COMPLETION_MESSAGES.length)
  if (idx === lastIdx) idx = (idx + 1) % COMPLETION_MESSAGES.length
  lastIdx = idx
  return COMPLETION_MESSAGES[idx]
}

export function CelebrationToast({ celebration, onDismiss }) {
  useEffect(() => {
    if (!celebration) return
    const ms = celebration.milestones?.length ? 6500 : 4000
    const timer = setTimeout(onDismiss, ms)
    return () => clearTimeout(timer)
  }, [celebration, onDismiss])

  if (!celebration) return null
  const hasMilestones = celebration.milestones?.length > 0

  return (
    <div className={`celebration-toast ${hasMilestones ? 'milestone' : ''}`} role="status" aria-live="polite">
      {hasMilestones && (
        <div className="confetti-burst" aria-hidden="true">
          {Array.from({ length: 12 }, (_, i) => <span key={i} className={`confetti c-${i % 4}`} />)}
        </div>
      )}
      <div className="celebration-icon">
        {hasMilestones ? <Trophy size={19} /> : <CheckCircle2 size={19} />}
      </div>
      <div className="celebration-body">
        <strong>{celebration.taskTitle}</strong>
        <p>{celebration.message}</p>
        {hasMilestones && (
          <div className="celebration-milestones">
            {celebration.milestones.map(m => (
              <span className="pill done" key={m.milestone_key || m.id}>
                <Sparkles size={12} /> {m.title}
              </span>
            ))}
          </div>
        )}
      </div>
      <button type="button" className="icon-button" aria-label="Dismiss celebration" onClick={onDismiss}>
        <X size={15} />
      </button>
    </div>
  )
}

export function WeeklyAchievementCard({ refreshKey }) {
  const [data, setData] = useState(null)

  useEffect(() => {
    let active = true
    api('/achievements')
      .then(res => { if (active) setData(res) })
      .catch(() => {})
    return () => { active = false }
  }, [refreshKey])

  if (!data) return null
  const weekly = data.weekly_summary
  const next = data.next_milestone
  const todaySummary = data.today_summary
  const pct = next ? Math.min(100, Math.round((next.current / Math.max(1, next.target)) * 100)) : 100

  return (
    <section className="panel stack achievement-card" aria-label="Weekly achievements">
      <div className="section-title">
        <div>
          <h3><Award size={17} style={{ display: 'inline', verticalAlign: '-3px', marginRight: 6 }} />Weekly achievements</h3>
          <p className="muted">{weekly.message}</p>
        </div>
        <span className="pill done tabular">{todaySummary.completion_pct}% today</span>
      </div>

      <div className="achievement-stats">
        <div className="achievement-chip">
          <small className="muted">Done this week</small>
          <strong className="tabular">{weekly.completed_this_week}</strong>
        </div>
        <div className="achievement-chip">
          <small className="muted">Best streak</small>
          <strong className="tabular"><Flame size={15} style={{ display: 'inline', verticalAlign: '-2px', color: 'var(--warning)' }} /> {weekly.best_streak}d</strong>
        </div>
        <div className="achievement-chip">
          <small className="muted">Milestones (week)</small>
          <strong className="tabular">{weekly.milestones_this_week ?? 0}</strong>
        </div>
        <div className="achievement-chip">
          <small className="muted">Remaining today</small>
          <strong className="tabular">{todaySummary.remaining}</strong>
        </div>
      </div>

      {next && (
        <div className="stack" style={{ gap: 6 }}>
          <div className="insight-bar-head">
            <small className="muted">Next milestone: <strong>{next.label}</strong></small>
            <small className="muted tabular">{next.current} / {next.target} ({pct}%)</small>
          </div>
          <progress value={next.current} max={Math.max(1, next.target)} aria-label="Next milestone progress" />
        </div>
      )}

      {weekly.achieved_titles?.length > 0 && (
        <div className="actions">
          {weekly.achieved_titles.map(title => (
            <span className="pill done" key={title}><Trophy size={12} /> {title}</span>
          ))}
        </div>
      )}
    </section>
  )
}
