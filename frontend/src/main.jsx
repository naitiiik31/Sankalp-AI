import { StrictMode, useCallback, useEffect, useMemo, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Link, NavLink, Navigate, Route, Routes, useLocation, useNavigate, useParams } from 'react-router-dom'
import {
  AlertCircle, ArrowLeft, ArrowRight, BarChart3, CalendarDays, Check, CircleCheck, ClipboardList,
  Flag, Flame, LayoutGrid, LogOut, MessageCircle, Mic, Pencil, Plus, Settings, Sparkles, Target, Timer, Trash2, Users,
} from 'lucide-react'
import { completionFillPercentage } from './chart'
import { api, auth, displayDate, localDate } from './data'
import { AuthScreen, Brand, ErrorNotice, GoalForm, ProfileForm, TaskForm } from './forms'
import { BuddyInviteAccept, BuddyPage } from './buddy'
import { CelebrationToast, WeeklyAchievementCard, pickCompletionMessage } from './celebrations'
import { Coach } from './coach'
import { EnergyCheckInPanel } from './energy'
import { FocusMode } from './focus'
import { Insights } from './insights'
import { RecoveryPanel } from './recovery'
import { ThemeProvider, ThemeToggle } from './theme'
import './style.css'

const navigation = [
  { to: '/', label: 'Dashboard', icon: LayoutGrid },
  { to: '/goals', label: 'Goals', icon: Target },
  { to: '/planner', label: 'Planner', icon: CalendarDays },
  { to: '/coach', label: 'Coach', icon: MessageCircle },
  { to: '/insights', label: 'Insights', icon: BarChart3 },
  { to: '/focus', label: 'Focus', icon: Timer },
  { to: '/buddy', label: 'Buddy', icon: Users },
  { to: '/settings', label: 'Settings', icon: Settings },
]

function addDays(isoDate, delta) {
  const date = new Date(`${isoDate}T00:00:00Z`)
  date.setUTCDate(date.getUTCDate() + delta)
  return date.toISOString().slice(0, 10)
}

function computeStreak(tasks, today) {
  const completedDates = new Set(tasks.filter(t => t.status === 'completed').map(t => t.scheduled_date))
  let cursor = completedDates.has(today) ? today : addDays(today, -1)
  let streak = 0
  while (completedDates.has(cursor)) {
    streak += 1
    cursor = addDays(cursor, -1)
  }
  return streak
}

function currentWeek(today) {
  const day = new Date(`${today}T00:00:00Z`).getUTCDay()
  const mondayOffset = day === 0 ? -6 : 1 - day
  return Array.from({ length: 7 }, (_, i) => addDays(today, mondayOffset + i))
}

function ButtonLink({ to, children, secondary = false }) {
  return <Link to={to} className={`button ${secondary ? 'secondary' : 'primary'}`}>{children}</Link>
}

function Header({ title, description, children }) {
  return <header className="page-heading">
    <div><h1>{title}</h1>{description && <p>{description}</p>}</div>{children}
  </header>
}

function Empty({ icon: Icon = ClipboardList, title, text, children }) {
  return <div className="empty panel"><span className="tile-icon"><Icon size={21} /></span>
    <h3>{title}</h3>{text && <p>{text}</p>}{children}
  </div>
}

function TaskList({ tasks, goals, today, onChanged, onEdit, onCompleted }) {
  const [busy, setBusy] = useState(null)
  const [error, setError] = useState('')

  async function change(task, method) {
    if (method === 'DELETE' && !window.confirm(`Delete “${task.title}”?`)) return
    const completing = method === 'PUT' && task.status !== 'completed'
    setBusy(task.id)
    setError('')
    try {
      await api(`/tasks/${task.id}`, method, method === 'PUT' ? {
        ...task, status: task.status === 'completed' ? 'pending' : 'completed',
      } : undefined)
      await onChanged()
      if (completing && onCompleted) onCompleted(task)
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy(null)
    }
  }

  const ordered = [...tasks].sort((a, b) => a.scheduled_date.localeCompare(b.scheduled_date) || a.title.localeCompare(b.title))
  return <div className="stack">
    <ErrorNotice message={error} />
    <ul className="task-list panel">
      {ordered.map(task => {
        const done = task.status === 'completed'
        const isOverdue = !done && today && task.scheduled_date < today
        return <li className={`task-row ${isOverdue ? 'is-overdue' : ''}`} key={task.id}>
          <button className={`task-check ${done ? 'done' : ''}`} type="button" disabled={!!busy}
            aria-label={`${done ? 'Reopen' : 'Complete'} ${task.title}`} onClick={() => change(task, 'PUT')}>
            {done && <Check size={14} strokeWidth={2.6} />}
          </button>
          <div className="task-content">
            <strong className={done ? 'struck' : ''}>{task.title}</strong>
            <span className="tabular">{goals?.find(goal => goal.id === task.goal_id)?.title || displayDate(task.scheduled_date)} · {task.estimated_minutes} min</span>
          </div>
          {isOverdue && <span className="pill overdue">Overdue</span>}
          {done && <span className="pill done">Done</span>}
          <span className={`pill ${task.priority}`}>{task.priority}</span>
          {onEdit && <>
            <button className="icon-button" type="button" disabled={!!busy} aria-label={`Edit ${task.title}`} onClick={() => onEdit(task)}><Pencil size={15} /></button>
            <button className="icon-button danger" type="button" disabled={!!busy} aria-label={`Delete ${task.title}`} onClick={() => change(task, 'DELETE')}><Trash2 size={15} /></button>
          </>}
        </li>
      })}
    </ul>
  </div>
}

function GoalCards({ goals, tasks }) {
  return <div className="goal-grid">{goals.map(goal => {
    const related = tasks.filter(task => task.goal_id === goal.id)
    const finished = related.filter(task => task.status === 'completed').length
    const pct = related.length ? Math.round((finished / related.length) * 100) : 0
    return <Link className="panel goal-card" to={`/goals/${goal.id}`} key={goal.id}>
      <div className="section-title">
        <span className="tile-icon"><Flag size={18} /></span>
        <span className="actions">
          <span className={`pill ${goal.priority}`}>{goal.priority}</span>
          {goal.status === 'completed' && <span className="pill done">Done</span>}
        </span>
      </div>
      <h3>{goal.title}</h3>
      <p>Due {displayDate(goal.due_date)} · {goal.daily_minutes} min/day</p>
      <progress value={finished} max={related.length || 1} aria-label={`Progress for ${goal.title}`} />
      <div className="goal-card-meta">
        <small className="tabular">{finished} of {related.length} tasks ({pct}%)</small>
        <ArrowRight size={15} className="muted" />
      </div>
    </Link>
  })}</div>
}

function WeeklyChart({ tasks, today }) {
  const weekDays = useMemo(() => currentWeek(today), [today])
  const stats = useMemo(() => weekDays.map(date => {
    const dayTasks = tasks.filter(t => t.scheduled_date === date)
    const done = dayTasks.filter(t => t.status === 'completed').length
    return {
      date,
      label: displayDate(date, { weekday: 'short' }),
      total: dayTasks.length,
      done,
    }
  }), [tasks, weekDays])

  return <section className="panel stack" aria-label="Weekly progress">
    <div className="section-title">
      <div>
        <h3>This week</h3>
        <p className="muted">Completed vs scheduled tasks</p>
      </div>
      <Link to="/planner">View planner <ArrowRight size={14} /></Link>
    </div>
    <div className="week-chart">
      {stats.map(day => {
        const heightPct = completionFillPercentage(day.done, day.total)
        return <div className={`week-col ${day.date === today ? 'today' : ''}`} key={day.date} title={`${day.date}: ${day.done}/${day.total} done`}>
          <span className="week-count">{day.done}/{day.total}</span>
          <div className="week-bar-track">
            <div className="week-bar-fill" style={{ height: `${heightPct}%` }} />
          </div>
          <span className="week-label">{day.label}</span>
        </div>
      })}
    </div>
  </section>
}

function Dashboard({ profile, goals, tasks, reload, today, onTaskCompleted, achievementKey }) {
  const todaysTasks = tasks.filter(task => task.scheduled_date === today)
  const doneToday = todaysTasks.filter(task => task.status === 'completed').length
  const overdueCount = tasks.filter(task => task.status === 'pending' && task.scheduled_date < today).length
  const active = goals.filter(goal => goal.status === 'active')
  const streak = useMemo(() => computeStreak(tasks, today), [tasks, today])

  return <div className="page-stack">
    <Header title="Dashboard" description={displayDate(today, { weekday: 'long', month: 'long', day: 'numeric' })}>
      <ButtonLink to="/goals/new"><Plus size={17} /> New goal</ButtonLink>
    </Header>

    <section className="welcome">
      <div className="welcome-copy">
        <span className="welcome-eyebrow"><Sparkles size={13} /> Sankalp AI</span>
        <h2>Welcome back, {profile.name}.</h2>
        <p>
          {overdueCount > 0
            ? `You have ${overdueCount} overdue task${overdueCount === 1 ? '' : 's'}. Review a safe recovery plan or talk to your coach.`
            : todaysTasks.length
              ? `${doneToday} of ${todaysTasks.length} tasks done today. Stay steady with small steps.`
              : 'No tasks scheduled today. Start a goal or talk to your voice coach.'}
        </p>
        <div className="welcome-actions">
          <ButtonLink to="/coach"><Mic size={16} /> Open Voice Coach</ButtonLink>
          {overdueCount > 0
            ? <ButtonLink to="/planner" secondary><CalendarDays size={16} /> Recover missed tasks</ButtonLink>
            : <ButtonLink to="/planner" secondary><CalendarDays size={16} /> Open Planner</ButtonLink>}
        </div>
      </div>
    </section>

    <div className="stats">
      <div className="panel stat">
        <span className="tile-icon"><Target size={19} /></span>
        <div><p>Active goals</p><strong>{active.length}</strong></div>
      </div>
      <div className="panel stat">
        <span className="tile-icon"><CircleCheck size={19} /></span>
        <div><p>Done today</p><strong>{doneToday} / {todaysTasks.length}</strong></div>
      </div>
      <div className={`panel stat ${overdueCount > 0 ? 'alert' : ''}`}>
        <span className="tile-icon"><AlertCircle size={19} /></span>
        <div><p>Overdue</p><strong>{overdueCount}</strong></div>
      </div>
      <div className="panel stat">
        <span className="tile-icon"><Flame size={19} /></span>
        <div><p>Streak</p><strong>{streak}d</strong></div>
      </div>
    </div>

    <div className="dashboard-grid">
      <section className="stack">
        <div className="section-title"><h2>Today’s priorities</h2><Link to="/planner">Open planner <ArrowRight size={14} /></Link></div>
        {todaysTasks.length ? <TaskList tasks={todaysTasks} goals={goals} today={today} onChanged={reload} onCompleted={onTaskCompleted} /> :
          <Empty title="Nothing scheduled today" text="Add a task to a goal when you’re ready." />}
      </section>
      <WeeklyChart tasks={tasks} today={today} />
    </div>

    <WeeklyAchievementCard refreshKey={achievementKey} />

    <section className="stack">
      <div className="section-title"><h2>Active goals</h2><Link to="/goals">All goals <ArrowRight size={14} /></Link></div>
      {active.length ? <GoalCards goals={active} tasks={tasks} /> :
        <Empty icon={Target} title="Start with a goal" text="Create a goal to give your tasks a place to go.">
          <ButtonLink to="/goals/new" secondary><Plus size={16} /> Create a goal</ButtonLink>
        </Empty>}
    </section>

    <section className="panel section-title">
      <div className="actions">
        <span className="tile-icon"><Users size={19} /></span>
        <div>
          <h3>Accountability Buddy</h3>
          <p className="muted">Share only what you approve with one trusted friend and receive voice nudges.</p>
        </div>
      </div>
      <ButtonLink to="/buddy" secondary>Manage buddy <ArrowRight size={15} /></ButtonLink>
    </section>
  </div>
}

function Goals({ goals, tasks }) {
  return <div className="page-stack">
    <Header title="Goals" description="Set a deadline, track milestones, and break work into realistic tasks.">
      <ButtonLink to="/goals/new"><Plus size={17} /> New goal</ButtonLink>
    </Header>
    {goals.length ? <GoalCards goals={goals} tasks={tasks} /> :
      <Empty icon={Target} title="No goals yet" text="Create a goal manually or ask Sarvam for a first-week plan." />}
  </div>
}

function GoalDetail({ goals, tasks, profile, reload, today }) {
  const { id } = useParams()
  const navigate = useNavigate()
  const goal = goals.find(item => item.id === id)
  const [milestones, setMilestones] = useState(null)
  const [editing, setEditing] = useState(false)
  const [taskForm, setTaskForm] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [milestoneError, setMilestoneError] = useState('')
  const goalId = goal?.id

  useEffect(() => {
    if (!goalId) return
    let active = true
    api(`/goals/${goalId}`).then(result => {
      if (active) setMilestones(result.milestones)
    }).catch(failure => { if (active) setMilestoneError(failure.message) })
    return () => { active = false }
  }, [goalId, attempt])

  if (!goal) return <Empty icon={Target} title="Goal not found"><ButtonLink to="/goals">View goals</ButtonLink></Empty>

  async function remove() {
    if (!window.confirm(`Delete “${goal.title}” and all its tasks and milestones?`)) return
    setBusy(true)
    setError('')
    try {
      await api(`/goals/${goal.id}`, 'DELETE')
      navigate('/goals')
      await reload()
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy(false)
    }
  }

  const related = tasks.filter(task => task.goal_id === goal.id)
  return <div className="page-stack">
    <Link className="back" to="/goals"><ArrowLeft size={16} /> All goals</Link>
    <Header title={goal.title} description={`${displayDate(goal.start_date)} – ${displayDate(goal.due_date)} · ${goal.daily_minutes} min/day · ${goal.status === 'completed' ? 'Completed' : 'Active'}`}>
      <div className="actions">
        <button className="button secondary" onClick={() => setEditing(!editing)} disabled={busy}><Pencil size={15} /> Edit goal</button>
        <button className="icon-button danger" aria-label="Delete goal" onClick={remove} disabled={busy}><Trash2 size={18} /></button>
      </div>
    </Header>
    <ErrorNotice message={error} />
    {goal.description && <p className="description">{goal.description}</p>}
    {editing && <GoalForm goal={goal} profile={profile} onCancel={() => setEditing(false)}
      onSaved={() => { setEditing(false); return reload() }} />}
    {milestones === null && !milestoneError && <p className="muted" role="status">Loading milestones…</p>}
    {milestoneError && <div className="stack"><ErrorNotice message={milestoneError} />
      <button className="button secondary" onClick={() => { setMilestoneError(''); setAttempt(attempt + 1) }}>Retry milestones</button>
    </div>}
    {!!milestones?.length && <section className="stack">
      <h2>Milestones</h2><ul className="panel milestone-list">
        {[...milestones].sort((a, b) => a.due_date.localeCompare(b.due_date)).map(item => <li key={item.id}>
          <Flag size={15} className="muted" /><strong>{item.title}</strong><span className="tabular">{displayDate(item.due_date)}</span>
        </li>)}
      </ul>
    </section>}
    <section className="stack">
      <div className="section-title"><h2>Tasks</h2>
        <button className="button primary" onClick={() => setTaskForm({})}><Plus size={16} /> New task</button>
      </div>
      {taskForm && <TaskForm key={taskForm.id ?? 'new'} task={taskForm.id ? taskForm : null} goal={goal} today={today}
        onCancel={() => setTaskForm(null)} onSaved={() => { setTaskForm(null); return reload() }} />}
      {related.length ? <TaskList tasks={related} today={today} onChanged={reload} onEdit={setTaskForm} /> :
        <Empty title="No tasks yet" text="Add the first step you want to take for this goal." />}
    </section>
  </div>
}

function Planner({ tasks, goals, profile, today, reload, onTaskCompleted }) {
  const [view, setView] = useState('list')
  const [filter, setFilter] = useState('all')
  const filteredTasks = useMemo(() => {
    if (filter === 'pending') return tasks.filter(t => t.status === 'pending')
    if (filter === 'completed') return tasks.filter(t => t.status === 'completed')
    if (filter === 'overdue') return tasks.filter(t => t.status === 'pending' && t.scheduled_date < today)
    return tasks
  }, [tasks, filter, today])
  const dates = [...new Set(filteredTasks.map(task => task.scheduled_date))].sort()
  const weekDates = useMemo(() => currentWeek(today), [today])

  return <div className="page-stack">
    <Header title="Planner" description="View scheduled capacity, overdue items, and safe backlog recovery.">
      <div className="actions">
        <div className="view-tabs" role="tablist" aria-label="Task filter">
          {[['all', 'All'], ['pending', 'Pending'], ['overdue', 'Overdue'], ['completed', 'Done']].map(([val, label]) => (
            <button key={val} type="button" role="tab" aria-selected={filter === val}
              className={filter === val ? 'active' : ''} onClick={() => setFilter(val)}>
              {label}
            </button>
          ))}
        </div>
        <div className="view-tabs" role="tablist" aria-label="Planner view">
          <button type="button" role="tab" aria-selected={view === 'list'} className={view === 'list' ? 'active' : ''} onClick={() => setView('list')}>Daily</button>
          <button type="button" role="tab" aria-selected={view === 'week'} className={view === 'week' ? 'active' : ''} onClick={() => setView('week')}>Weekly</button>
        </div>
        <ButtonLink to="/goals" secondary><Target size={16} /> Goals</ButtonLink>
      </div>
    </Header>

    <EnergyCheckInPanel tasks={tasks} today={today} onApplied={reload} />
    <RecoveryPanel tasks={tasks} profile={profile} today={today} onApplied={reload} />

    {view === 'week' ? (
      <div className="planner-week-grid">
        {weekDates.map(date => {
          const dayTasks = filteredTasks.filter(t => t.scheduled_date === date)
          const booked = tasks.filter(t => t.scheduled_date === date).reduce((sum, t) => sum + t.estimated_minutes, 0)
          const over = booked > profile.daily_minutes
          return <section className="panel stack week-day-card" key={date}>
            <div className="day-header">
              <h3>{displayDate(date, { weekday: 'short', month: 'short', day: 'numeric' })}</h3>
              <span className={`capacity-inline ${over ? 'over' : ''}`}>{booked}/{profile.daily_minutes}m</span>
            </div>
            {dayTasks.length ? (
              <ul className="week-task-list">
                {dayTasks.map(t => (
                  <li className="week-task-row" key={t.id}>
                    <span className={`week-task-title ${t.status === 'completed' ? 'struck' : ''}`} title={t.title}>{t.title}</span>
                    <span className="week-task-duration">{t.estimated_minutes}m</span>
                  </li>
                ))}
              </ul>
            ) : <p className="muted">{filter === 'all' ? 'Free day' : 'No matching tasks'}</p>}
          </section>
        })}
      </div>
    ) : dates.length ? dates.map(date => {
      const dayTasks = filteredTasks.filter(task => task.scheduled_date === date)
      const booked = tasks.filter(task => task.scheduled_date === date).reduce((sum, t) => sum + t.estimated_minutes, 0)
      const over = booked > profile.daily_minutes
      return <section className="stack" key={date}>
        <div className="day-header">
          <h2>{displayDate(date, { weekday: 'long', month: 'short', day: 'numeric' })}</h2>
          <div className={`capacity-inline ${over ? 'over' : ''}`}>
            <span>{booked} / {profile.daily_minutes} min</span>
            <progress value={Math.min(booked, profile.daily_minutes)} max={profile.daily_minutes || 1} aria-label="Daily capacity" />
          </div>
        </div>
        <TaskList tasks={dayTasks} goals={goals} today={today} onChanged={reload} onCompleted={onTaskCompleted} />
      </section>
    }) : <Empty title={filter === 'all' ? 'Your planner is empty' : 'No matching tasks'} text={filter === 'all' ? 'Add a task to a goal to see it here.' : 'Switch the filter back to All to see your scheduled tasks.'} />}
  </div>
}

function Workspace({ session }) {
  const navigate = useNavigate()
  const location = useLocation()
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [celebration, setCelebration] = useState(null)
  const [achievementKey, setAchievementKey] = useState(0)
  const reload = useCallback(async () => {
    setError('')
    try {
      const profile = await api('/profile')
      const [goals, tasks] = profile ? await Promise.all([api('/goals'), api('/tasks')]) : [[], []]
      setData({ profile, goals, tasks })
    } catch (failure) {
      setError(failure.message)
    }
  }, [])

  const onTaskCompleted = useCallback(async task => {
    const message = pickCompletionMessage()
    setCelebration({ taskTitle: task.title, message, milestones: [] })
    try {
      const result = await api('/achievements/evaluate', 'POST')
      setAchievementKey(k => k + 1)
      if (result?.newly_earned?.length) {
        setCelebration({ taskTitle: task.title, message, milestones: result.newly_earned })
      }
    } catch {
      // Keep the simple task completion feedback even if achievements table isn't migrated yet.
    }
  }, [])

  useEffect(() => { void reload() }, [reload])

  async function signOut() {
    const { error: failure } = await auth.signOut({ scope: 'local' })
    if (failure) setError(failure.message)
    else navigate('/')
  }

  if (!data || !data.profile) return <div className="setup">
    <div className="section-title">
      <Brand />
      <div className="actions">
        <ThemeToggle compact />
        <button className="text-button" onClick={signOut}><LogOut size={16} /> Sign out</button>
      </div>
    </div>
    <ErrorNotice message={error} />
    {!data && (error ? <button className="button secondary" onClick={reload}>Retry</button> : <p className="muted" role="status">Loading your workspace…</p>)}
    {data && <><Header title="Set up your workspace" description="Set your daily availability and plan language." />
      <ProfileForm onSaved={profile => setData({ ...data, profile })} /></>}
  </div>

  const props = { ...data, reload, today: localDate(data.profile.timezone), onTaskCompleted, achievementKey }
  return <div className="workspace">
    <aside className="sidebar">
      <Link to="/" aria-label="Sankalp AI home"><Brand /></Link>
      <nav aria-label="Main navigation">{navigation.map(({ to, label, icon: Icon }) =>
        <NavLink to={to} end={to === '/'} key={to}><Icon size={18} strokeWidth={2} />{label}</NavLink>,
      )}</nav>
      <div className="sidebar-footer">
        <ThemeToggle />
        <div className="account">
          <span className="avatar" aria-hidden="true">{data.profile.name.slice(0, 1).toUpperCase()}</span>
          <div><strong>{data.profile.name}</strong><small>{session.user.email}</small></div>
          <button type="button" className="icon-button" aria-label="Sign out" title="Sign out" onClick={signOut}><LogOut size={17} /></button>
        </div>
      </div>
    </aside>

    <header className="mobile-topbar">
      <Link to="/" aria-label="Sankalp AI home"><Brand /></Link>
      <div className="mobile-topbar-actions">
        <ThemeToggle compact />
        <button type="button" className="icon-button" aria-label="Sign out" onClick={signOut}><LogOut size={17} /></button>
      </div>
    </header>

    <main className="main-content">
      <ErrorNotice message={error} />
      {error && <button className="button secondary retry" onClick={reload}>Retry loading</button>}
      <Routes>
        <Route path="/" element={<Dashboard {...props} />} />
        <Route path="/goals" element={<Goals {...props} />} />
        <Route path="/goals/new" element={<div className="page-stack">
          <Link className="back" to="/goals"><ArrowLeft size={16} /> All goals</Link>
          <Header title="Create a goal" description="Save a goal manually or preview a Sarvam plan for its first week." />
          <GoalForm key={location.key} profile={data.profile} draft={location.state?.draft} onSaved={async id => { await reload(); navigate(`/goals/${id}`) }} />
        </div>} />
        <Route path="/goals/:id" element={<GoalDetail {...props} />} />
        <Route path="/planner" element={<Planner {...props} />} />
        <Route path="/coach" element={<Coach profile={data.profile} onChanged={reload} />} />
        <Route path="/insights" element={<Insights />} />
        <Route path="/focus" element={<FocusMode tasks={data.tasks} />} />
        <Route path="/buddy" element={<BuddyPage currentUserId={session.user.id} />} />
        <Route path="/buddy/invite/:token" element={<BuddyInviteAccept />} />
        <Route path="/settings" element={<div className="page-stack">
          <Header title="Settings" description="Manage your availability, language, and appearance." />
          <section className="panel stack form-panel">
            <h3>Appearance</h3>
            <p className="muted">Choose Light, Dark, or follow your device preference.</p>
            <div><ThemeToggle /></div>
          </section>
          <ProfileForm profile={data.profile} onSaved={profile => setData({ ...data, profile })} />
        </div>} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </main>

    <nav className="mobile-nav" aria-label="Mobile navigation">
      {navigation.map(({ to, label, icon: Icon }) =>
        <NavLink to={to} end={to === '/'} key={to}><Icon size={18} strokeWidth={2} />{label}</NavLink>,
      )}
    </nav>
    <CelebrationToast celebration={celebration} onDismiss={() => setCelebration(null)} />
  </div>
}

function App() {
  const [session, setSession] = useState(auth ? undefined : null)
  useEffect(() => {
    if (!auth) return
    const { data: { subscription } } = auth.onAuthStateChange((event, next) => setSession(next))
    return () => subscription.unsubscribe()
  }, [])
  if (session === undefined) return <main className="setup" role="status">Checking your session…</main>
  return session ? <Workspace session={session} key={session.user.id} /> : <AuthScreen />
}

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <ThemeProvider>
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </ThemeProvider>
  </StrictMode>,
)
