import { useEffect, useState } from 'react'
import { BatteryLow, BatteryMedium, BatteryFull, Clock3, Sparkles } from 'lucide-react'
import { api } from './data'
import { ErrorNotice } from './forms'
import { ProposalCard } from './recovery'

const ENERGY_OPTIONS = [
  { value: 'low', label: 'Low Energy', icon: BatteryLow, hint: 'Smaller, easier wins first' },
  { value: 'medium', label: 'Medium Energy', icon: BatteryMedium, hint: 'Balanced priority & size' },
  { value: 'high', label: 'High Energy', icon: BatteryFull, hint: 'Demanding, high-impact first' },
]

const TIME_PRESETS = [
  { minutes: 15, label: '15m' },
  { minutes: 30, label: '30m' },
  { minutes: 60, label: '1h' },
  { minutes: 120, label: '2h' },
]

export function EnergyCheckInPanel({ tasks, today, onApplied }) {
  const todayPending = tasks.filter(t => t.status === 'pending' && t.scheduled_date === today)
  const [open, setOpen] = useState(false)
  const [energy, setEnergy] = useState('medium')
  const [minutes, setMinutes] = useState(60)
  const [custom, setCustom] = useState(false)
  const [result, setResult] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    api('/energy/today').then(row => {
      if (row) {
        setEnergy(row.energy_level)
        setMinutes(row.available_minutes)
        setCustom(!TIME_PRESETS.some(p => p.minutes === row.available_minutes))
      }
    }).catch(() => {})
  }, [])

  async function generate(event) {
    event?.preventDefault?.()
    setBusy(true)
    setError('')
    try {
      const safeMins = Math.max(0, Math.min(720, Number(minutes) || 0))
      const res = await api('/schedule/energy-propose', 'POST', {
        energy_level: energy,
        available_minutes: safeMins,
      })
      setResult(res)
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="panel stack">
      <div className="section-title">
        <div>
          <h2><Sparkles size={18} style={{ display: 'inline', verticalAlign: '-3px', marginRight: 6 }} />Daily energy check-in</h2>
          <p className="muted">
            Adapt today’s {todayPending.length} pending task{todayPending.length === 1 ? '' : 's'} to your energy & time — review before applying.
          </p>
        </div>
        <button type="button" className="button secondary" onClick={() => setOpen(!open)}>
          {open ? 'Hide' : 'Adapt today'}
        </button>
      </div>

      {open && (
        <div className="stack">
          <form className="stack" onSubmit={generate}>
            <div className="stack" style={{ gap: 8 }}>
              <small><strong>Energy level</strong></small>
              <div className="energy-options" role="radiogroup" aria-label="Daily energy level">
                {ENERGY_OPTIONS.map(({ value, label, icon: Icon, hint }) => {
                  const active = energy === value
                  return (
                    <button
                      key={value}
                      type="button"
                      role="radio"
                      aria-checked={active}
                      className={`energy-option ${active ? 'active' : ''}`}
                      onClick={() => setEnergy(value)}
                    >
                      <Icon size={18} />
                      <strong>{label}</strong>
                      <small className="muted">{hint}</small>
                    </button>
                  )
                })}
              </div>
            </div>

            <div className="stack" style={{ gap: 8 }}>
              <small><strong><Clock3 size={13} style={{ display: 'inline', verticalAlign: '-2px', marginRight: 4 }} />Available time today</strong></small>
              <div className="actions">
                {TIME_PRESETS.map(p => (
                  <button
                    key={p.minutes}
                    type="button"
                    className={`button ${!custom && Number(minutes) === p.minutes ? 'primary' : 'secondary'}`}
                    onClick={() => { setCustom(false); setMinutes(p.minutes) }}
                  >
                    {p.label}
                  </button>
                ))}
                <button
                  type="button"
                  className={`button ${custom ? 'primary' : 'secondary'}`}
                  onClick={() => setCustom(true)}
                >
                  Custom
                </button>
                {custom && (
                  <input
                    type="number"
                    min={0}
                    max={720}
                    value={minutes}
                    aria-label="Custom available minutes"
                    style={{ width: 110, marginTop: 0 }}
                    onChange={e => setMinutes(e.target.value)}
                  />
                )}
              </div>
            </div>

            <div>
              <button className="button primary" disabled={busy}>
                <Sparkles size={15} /> {busy ? 'Building plan…' : 'Generate adaptive proposal'}
              </button>
            </div>
          </form>

          <ErrorNotice message={error} />

          {result && (
            <div className="stack">
              {result.selected_today?.length > 0 && (
                <div className="panel stack" style={{ background: 'var(--bg-subtle)' }}>
                  <small><strong>Prioritized for today ({result.selected_today.length})</strong></small>
                  <ul className="proposal-list">
                    {result.selected_today.map(item => (
                      <li key={item.task_id}>
                        <div className="proposal-move">
                          <strong>{item.title}</strong>
                          <span className="pill-row">
                            <span className={`pill ${item.priority}`}>{item.priority}</span>
                            <span>{item.estimated_minutes} min</span>
                          </span>
                        </div>
                        <small className="muted">{item.reason}</small>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              <ProposalCard
                proposal={result.proposal}
                busyExternal={busy}
                onRegenerate={generate}
                onUpdated={async updated => {
                  setResult(prev => (prev ? { ...prev, proposal: updated } : prev))
                  if (updated.status === 'approved' && onApplied) await onApplied()
                }}
              />
            </div>
          )}
        </div>
      )}
    </section>
  )
}
