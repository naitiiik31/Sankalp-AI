import { useState } from 'react'
import { ArrowRight, CalendarCheck2, Check, Mic, Plus, ShieldCheck, Sparkles, X } from 'lucide-react'
import { COACHING_LANGUAGES, api, auth, displayDate, localDate, timezone, weekdays } from './data'
import { ThemeToggle } from './theme'

export function ErrorNotice({ message }) {
  return message ? <p className="notice error" role="alert">{message}</p> : null
}

export function Brand() {
  return <div className="brand"><span><Sparkles size={19} /></span>Sankalp <b>AI</b></div>
}

export function AuthScreen() {
  const [register, setRegister] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  async function submit(event) {
    event.preventDefault()
    setError('')
    setNotice('')
    setBusy(true)
    const form = new FormData(event.currentTarget)
    const credentials = { email: form.get('email'), password: form.get('password') }
    try {
      if (!auth) throw new Error('Supabase is not configured. Add the project settings to enable sign-in.')
      const result = register ? await auth.signUp({
        ...credentials, options: { emailRedirectTo: window.location.origin },
      }) : await auth.signInWithPassword(credentials)
      if (result.error) throw result.error
      if (register) {
        if (result.data.session) {
          setNotice('Account created successfully. You can continue to your workspace.')
        } else {
          setNotice('Account created successfully. If email confirmation is still enabled in Supabase Auth, verify your email or disable Confirm email in Supabase Dashboard (Authentication → Providers → Email) to sign in immediately.')
        }
      }
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy(false)
    }
  }

  return <div className="auth-layout">
    <section className="auth-intro">
      <Brand />
      <div className="stack">
        <h1>Big goals.<br />Small daily steps.</h1>
        <p>Turn ambitious plans into a realistic schedule, talk to your multilingual voice coach, and recover smoothly when life interrupts.</p>
        <ul className="auth-features">
          <li><Mic size={16} /> Multilingual voice coach (Hinglish, Hindi, English, Gujarati)</li>
          <li><CalendarCheck2 size={16} /> Deterministic schedule recovery with zero silent overload</li>
          <li><ShieldCheck size={16} /> Preview and approve every AI change before saving</li>
        </ul>
      </div>
      <small className="muted">Sankalp AI · Built for focused execution</small>
    </section>
    <main className="auth-main">
      <div className="auth-theme-corner"><ThemeToggle compact /></div>
      <form className="auth-form stack" onSubmit={submit} key={String(register)}>
        <div>
          <h2>{register ? 'Create your account' : 'Welcome back'}</h2>
          <p className="muted">{register ? 'Start planning with realistic daily limits.' : 'Sign in to continue your streak.'}</p>
        </div>
        <label>Email<input type="email" name="email" autoComplete="email" placeholder="you@example.com" required /></label>
        <label>Password<input type="password" name="password" minLength={register ? 8 : 1}
          autoComplete={register ? 'new-password' : 'current-password'} placeholder="••••••••" required /></label>
        <ErrorNotice message={error || (!auth && 'Sign-in is unavailable until Supabase is configured.')} />
        {notice && <p className="notice success" role="status">{notice}</p>}
        <button className="button primary" disabled={busy || !auth}>{busy ? 'Please wait…' : register ? 'Create account' : 'Sign in'}<ArrowRight size={16} /></button>
        <button type="button" className="text-button" disabled={busy} onClick={() => {
          setRegister(!register)
          setError('')
          setNotice('')
        }}>{register ? 'Already have an account? Sign in' : 'New to Sankalp? Create an account'}</button>
      </form>
    </main>
  </div>
}

export function ProfileForm({ profile, onSaved }) {
  const [days, setDays] = useState(profile?.rest_days ?? [6])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState(false)

  async function submit(event) {
    event.preventDefault()
    setBusy(true)
    setError('')
    setSaved(false)
    const values = Object.fromEntries(new FormData(event.currentTarget))
    try {
      onSaved(await api('/profile', 'PUT', { ...values, daily_minutes: Number(values.daily_minutes), rest_days: days }))
      setSaved(true)
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy(false)
    }
  }

  return <form className="panel stack form-panel" onSubmit={submit}>
    <label>Name<input name="name" defaultValue={profile?.name} maxLength={80} required /></label>
    <div className="fields">
      <label>Plan language<select name="language" defaultValue={profile?.language ?? 'Hinglish'}>
        {COACHING_LANGUAGES.map(({ value, label }) => <option key={value} value={value}>{label}</option>)}
      </select></label>
      <label>Timezone<input name="timezone" defaultValue={profile?.timezone ?? timezone}
        placeholder="Asia/Kolkata" maxLength={80} required /></label>
    </div>
    <label>Available minutes per day<input name="daily_minutes" type="number" min="1" max="720"
      defaultValue={profile?.daily_minutes ?? 60} required /></label>
    <fieldset><legend>Rest days</legend><div className="days">
      {weekdays.map((day, index) => <label key={day} className="day">
        <input type="checkbox" checked={days.includes(index)} onChange={() => {
          setDays(days.includes(index) ? days.filter(item => item !== index) : [...days, index])
        }} /><span>{day}</span>
      </label>)}
    </div></fieldset>
    <ErrorNotice message={error} />
    {saved && <p role="status" className="notice">Preferences saved.</p>}
    <div><button className="button primary" disabled={busy}>{busy ? 'Saving…' : profile ? 'Save preferences' : 'Start planning'}<ArrowRight size={17} /></button></div>
  </form>
}

function Priority({ value }) {
  return <label>Priority<select name="priority" defaultValue={value ?? 'medium'}>
    <option value="low">Low</option><option value="medium">Medium</option><option value="high">High</option>
  </select></label>
}

export function PlanPreview({ preview, busy, onDiscard, onApprove }) {
  const dates = [...new Set(preview.plan.tasks.map(task => task.scheduled_date))].sort()
  return <section className="preview stack" aria-label="Plan preview">
    <div className="section-title"><h3><Sparkles size={17} /> First-week preview</h3>
      <button className="icon-button" type="button" aria-label="Discard preview" onClick={onDiscard} disabled={busy}><X size={18} /></button>
    </div>
    <p>Review the schedule for {preview.goal.title} before saving.</p>
    <div><h4>Milestones</h4><ul className="preview-list">
      {preview.plan.milestones.map((item, index) => <li key={index}>{item.title}<span>{displayDate(item.due_date)}</span></li>)}
    </ul></div>
    <div><h4>Scheduled tasks</h4>
      {dates.map(date => {
        const tasks = preview.plan.tasks.filter(task => task.scheduled_date === date)
        return <div className="preview-day" key={date}>
          <strong>{displayDate(date, { weekday: 'short', month: 'short', day: 'numeric' })}</strong>
          <ul className="preview-list">{tasks.map((task, index) => <li key={index}>{task.title}<span>{task.estimated_minutes} min</span></li>)}</ul>
        </div>
      })}
    </div>
    <div><button className="button primary" type="button" disabled={busy} onClick={onApprove}>
      <Check size={17} />{busy ? 'Saving…' : 'Approve and save'}
    </button></div>
  </section>
}

export function GoalForm({ goal, draft, profile, onSaved, onCancel }) {
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [preview, setPreview] = useState(null)
  const [start, setStart] = useState(goal?.start_date ?? localDate(profile.timezone))

  async function submit(event) {
    event.preventDefault()
    const action = event.nativeEvent.submitter?.value ?? 'save'
    const values = Object.fromEntries(new FormData(event.currentTarget))
    const payload = { ...values, daily_minutes: Number(values.daily_minutes) }
    setBusy(action)
    setError('')
    setPreview(null)
    try {
      if (action === 'generate') setPreview(await api('/goals/generate', 'POST', payload))
      else {
        const saved = await api(goal ? `/goals/${goal.id}` : '/goals', goal ? 'PUT' : 'POST', payload)
        onSaved(saved.id)
      }
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy('')
    }
  }

  async function approve() {
    setBusy('approve')
    setError('')
    try {
      const saved = await api('/goals/approve', 'POST', preview)
      onSaved(saved.id)
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy('')
    }
  }

  return <div className="panel stack form-panel">
    <form className="stack" onSubmit={submit} onChange={() => { setPreview(null); setError('') }}>
      <label>Goal title<input name="title" defaultValue={goal?.title ?? draft?.title} placeholder="e.g. Prepare for my next exam" maxLength={120} required /></label>
      <label>Description <span className="muted">(optional)</span><textarea name="description" defaultValue={goal?.description ?? draft?.description} rows="3" maxLength={1000} /></label>
      <div className="fields">
        <label>Start date<input name="start_date" type="date" value={start} onChange={event => setStart(event.target.value)} required /></label>
        <label>Deadline<input name="due_date" type="date" min={start} defaultValue={goal?.due_date ?? localDate(profile.timezone, 6)} required /></label>
      </div>
      <div className="fields">
        <label>Minutes per day<input name="daily_minutes" type="number" min="1" max="720" defaultValue={goal?.daily_minutes ?? profile.daily_minutes} required /></label>
        <Priority value={goal?.priority} />
      </div>
      {goal && <label>Status<select name="status" defaultValue={goal.status}>
        <option value="active">Active</option><option value="completed">Completed</option>
      </select></label>}
      <div className="actions">
        <button className="button primary" value="save" disabled={!!busy}>{busy === 'save' ? 'Saving…' : goal ? 'Save changes' : 'Save manual goal'}</button>
        {!goal && <button className="button secondary" value="generate" disabled={!!busy}>
          <Sparkles size={17} />{busy === 'generate' ? 'Generating…' : 'Generate with AI'}
        </button>}
        {onCancel && <button type="button" className="text-button" disabled={!!busy} onClick={onCancel}>Cancel</button>}
      </div>
    </form>
    {preview && <PlanPreview preview={preview} busy={!!busy} onDiscard={() => setPreview(null)} onApprove={approve} />}
    <ErrorNotice message={error} />
  </div>
}

export function TaskForm({ task, goal, today, onSaved, onCancel }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function submit(event) {
    event.preventDefault()
    setBusy(true)
    setError('')
    const values = Object.fromEntries(new FormData(event.currentTarget))
    try {
      await api(task ? `/tasks/${task.id}` : '/tasks', task ? 'PUT' : 'POST', {
        ...values, goal_id: goal.id, estimated_minutes: Number(values.estimated_minutes), status: task?.status ?? 'pending',
      })
      onSaved()
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy(false)
    }
  }

  return <form className="panel stack" onSubmit={submit}>
    <label>Task title<input name="title" defaultValue={task?.title} maxLength={120} required /></label>
    <div className="fields">
      <label>Scheduled date<input type="date" name="scheduled_date" defaultValue={task?.scheduled_date ?? (today > goal.start_date ? today : goal.start_date)} required /></label>
      <label>Estimated minutes<input type="number" name="estimated_minutes" min="1" max="720" defaultValue={task?.estimated_minutes ?? 30} required /></label>
    </div>
    <Priority value={task?.priority} />
    <ErrorNotice message={error} />
    <div className="actions">
      <button className="button primary" disabled={busy}><Plus size={16} />{busy ? 'Saving…' : task ? 'Save task' : 'Add task'}</button>
      <button type="button" className="text-button" disabled={busy} onClick={onCancel}>Cancel</button>
    </div>
  </form>
}
