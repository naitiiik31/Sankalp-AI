import { StrictMode, useCallback, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Link, NavLink, Navigate, Route, Routes, useLocation, useNavigate, useParams } from 'react-router-dom'
import {
  ArrowLeft, ArrowRight, CalendarDays, Check, CircleCheck, ClipboardList, Clock3,
  Flag, LayoutGrid, LogOut, MessageCircle, Pencil, Plus, Settings, Target, Trash2,
} from 'lucide-react'
import { api, auth, displayDate, localDate } from './data'
import { AuthScreen, Brand, ErrorNotice, GoalForm, ProfileForm, TaskForm } from './forms'
import { Coach } from './coach'
import { RecoveryPanel } from './recovery'
import './style.css'

const navigation = [
  { to: '/', label: 'Dashboard', icon: LayoutGrid },
  { to: '/goals', label: 'Goals', icon: Target },
  { to: '/planner', label: 'Planner', icon: CalendarDays },
  { to: '/coach', label: 'Coach', icon: MessageCircle },
  { to: '/settings', label: 'Settings', icon: Settings },
]

function ButtonLink({ to, children, secondary = false }) {
  return <Link to={to} className={`button ${secondary ? 'secondary' : 'primary'}`}>{children}</Link>
}

function Header({ title, description, children }) {
  return <header className="page-heading">
    <div><h1>{title}</h1>{description && <p>{description}</p>}</div>{children}
  </header>
}

function Empty({ icon: Icon = ClipboardList, title, text, children }) {
  return <div className="empty panel"><span className="tile-icon"><Icon size={23} /></span>
    <h3>{title}</h3>{text && <p>{text}</p>}{children}
  </div>
}

function TaskList({ tasks, goals, onChanged, onEdit }) {
  const [busy, setBusy] = useState(null)
  const [error, setError] = useState('')

  async function change(task, method) {
    if (method === 'DELETE' && !window.confirm(`Delete “${task.title}”?`)) return
    setBusy(task.id)
    setError('')
    try {
      await api(`/tasks/${task.id}`, method, method === 'PUT' ? {
        ...task, status: task.status === 'completed' ? 'pending' : 'completed',
      } : undefined)
      await onChanged()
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
        return <li className="task-row" key={task.id}>
          <button className={`task-check ${done ? 'done' : ''}`} type="button" disabled={!!busy}
            aria-label={`${done ? 'Reopen' : 'Complete'} ${task.title}`} onClick={() => change(task, 'PUT')}>
            {done && <Check size={16} />}
          </button>
          <div className="task-content">
            <strong className={done ? 'struck' : ''}>{task.title}</strong>
            <span>{goals?.find(goal => goal.id === task.goal_id)?.title || displayDate(task.scheduled_date)} · {task.estimated_minutes} min</span>
          </div>
          <span className={`pill ${task.priority}`}>{task.priority}</span>
          {onEdit && <>
            <button className="icon-button" type="button" disabled={!!busy} aria-label={`Edit ${task.title}`} onClick={() => onEdit(task)}><Pencil size={16} /></button>
            <button className="icon-button danger" type="button" disabled={!!busy} aria-label={`Delete ${task.title}`} onClick={() => change(task, 'DELETE')}><Trash2 size={16} /></button>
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
    return <Link className="panel goal-card" to={`/goals/${goal.id}`} key={goal.id}>
      <div className="section-title"><span className="tile-icon"><Flag size={19} /></span><span className={`pill ${goal.priority}`}>{goal.priority}</span></div>
      <h3>{goal.title}</h3>
      <p>Due {displayDate(goal.due_date)} · {goal.status === 'completed' ? 'Completed' : 'Active'}</p>
      <progress value={finished} max={related.length || 1} aria-label={`Progress for ${goal.title}`} />
      <div className="section-title"><small>{finished} of {related.length} tasks complete</small><ArrowRight size={16} /></div>
    </Link>
  })}</div>
}

function Dashboard({ profile, goals, tasks, reload, today }) {
  const todaysTasks = tasks.filter(task => task.scheduled_date === today)
  const done = todaysTasks.filter(task => task.status === 'completed').length
  const minutes = todaysTasks.reduce((total, task) => total + task.estimated_minutes, 0)
  const active = goals.filter(goal => goal.status === 'active')
  return <div className="page-stack">
    <Header title="Dashboard" description={displayDate(today, { weekday: 'long', month: 'long', day: 'numeric' })}>
      <ButtonLink to="/goals/new"><Plus size={18} /> New goal</ButtonLink>
    </Header>
    <section className="welcome">
      <div><h2>Good to see you,<br />{profile.name}.</h2><p>See what’s planned for today and decide what to do next.</p></div>
      <span className="welcome-art" aria-hidden="true"><Target strokeWidth={1} size={112} /></span>
    </section>
    <div className="stats">
      {[
        [Target, 'Active goals', active.length],
        [CircleCheck, 'Tasks done today', `${done} / ${todaysTasks.length}`],
        [Clock3, 'Planned today', `${minutes} min`],
      ].map(([Icon, label, value]) => <div className="panel stat" key={label}>
        <span className="tile-icon"><Icon size={19} /></span><div><p>{label}</p><strong>{value}</strong></div>
      </div>)}
    </div>
    <section className="stack">
      <div className="section-title"><h2>Today’s tasks</h2><Link to="/planner">Open planner <ArrowRight size={15} /></Link></div>
      {todaysTasks.length ? <TaskList tasks={todaysTasks} goals={goals} onChanged={reload} /> :
        <Empty title="Nothing scheduled today" text="Add a task to a goal when you’re ready." />}
    </section>
    <section className="stack">
      <div className="section-title"><h2>Active goals</h2><Link to="/goals">All goals <ArrowRight size={15} /></Link></div>
      {active.length ? <GoalCards goals={active} tasks={tasks} /> :
        <Empty icon={Target} title="Start with a goal" text="Create a goal to give your tasks a place to go.">
          <ButtonLink to="/goals/new" secondary><Plus size={17} /> Create a goal</ButtonLink>
        </Empty>}
    </section>
  </div>
}

function Goals({ goals, tasks }) {
  return <div className="page-stack">
    <Header title="Goals" description="Set a deadline and break your work into tasks.">
      <ButtonLink to="/goals/new"><Plus size={18} /> New goal</ButtonLink>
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
        <button className="button secondary" onClick={() => setEditing(!editing)} disabled={busy}><Pencil size={16} /> Edit goal</button>
        <button className="icon-button danger" aria-label="Delete goal" onClick={remove} disabled={busy}><Trash2 size={19} /></button>
      </div>
    </Header>
    <ErrorNotice message={error} />
    {goal.description && <p className="description">{goal.description}</p>}
    {editing && <GoalForm goal={goal} profile={profile} onCancel={() => setEditing(false)}
      onSaved={() => { setEditing(false); return reload() }} />}
    {milestones === null && !milestoneError && <p role="status">Loading milestones…</p>}
    {milestoneError && <div className="stack"><ErrorNotice message={milestoneError} />
      <button className="button secondary" onClick={() => { setMilestoneError(''); setAttempt(attempt + 1) }}>Retry milestones</button>
    </div>}
    {!!milestones?.length && <section className="stack">
      <h2>Milestones</h2><ul className="panel milestone-list">
        {[...milestones].sort((a, b) => a.due_date.localeCompare(b.due_date)).map(item => <li key={item.id}>
          <Flag size={16} /><strong>{item.title}</strong><span>{displayDate(item.due_date)}</span>
        </li>)}
      </ul>
    </section>}
    <section className="stack">
      <div className="section-title"><h2>Tasks</h2>
        <button className="button primary" onClick={() => setTaskForm({})}><Plus size={17} /> New task</button>
      </div>
      {taskForm && <TaskForm key={taskForm.id ?? 'new'} task={taskForm.id ? taskForm : null} goal={goal} today={today}
        onCancel={() => setTaskForm(null)} onSaved={() => { setTaskForm(null); return reload() }} />}
      {related.length ? <TaskList tasks={related} onChanged={reload} onEdit={setTaskForm} /> :
        <Empty title="No tasks yet" text="Add the first step you want to take for this goal." />}
    </section>
  </div>
}

function Planner({ tasks, goals, profile, today, reload }) {
  const dates = [...new Set(tasks.map(task => task.scheduled_date))].sort()
  return <div className="page-stack">
    <Header title="Planner" description="Your scheduled tasks, grouped by day."><ButtonLink to="/goals" secondary><Target size={17} /> Manage goals</ButtonLink></Header>
    <RecoveryPanel tasks={tasks} profile={profile} today={today} onApplied={reload} />
    {dates.length ? dates.map(date => <section className="stack" key={date}>
      <h2>{displayDate(date, { weekday: 'long', month: 'short', day: 'numeric' })}</h2>
      <TaskList tasks={tasks.filter(task => task.scheduled_date === date)} goals={goals} onChanged={reload} />
    </section>) : <Empty title="Your planner is empty" text="Add a task to a goal to see it here." />}
  </div>
}

function Workspace({ session }) {
  const navigate = useNavigate()
  const location = useLocation()
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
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

  useEffect(() => { void reload() }, [reload])

  async function signOut() {
    const { error: failure } = await auth.signOut({ scope: 'local' })
    if (failure) setError(failure.message)
    else navigate('/')
  }

  if (!data || !data.profile) return <div className="setup">
    <div className="section-title"><Brand /><button className="text-button" onClick={signOut}><LogOut size={16} /> Sign out</button></div>
    <ErrorNotice message={error} />
    {!data && (error ? <button className="button secondary" onClick={reload}>Retry</button> : <p role="status">Loading your workspace…</p>)}
    {data && <><Header title="Set up your workspace" description="Set your daily availability and plan language." />
      <ProfileForm onSaved={profile => setData({ ...data, profile })} /></>}
  </div>

  const props = { ...data, reload, today: localDate(data.profile.timezone) }
  return <div className="workspace">
    <aside className="sidebar">
      <Link to="/" aria-label="Sankalp AI home"><Brand /></Link>
      <nav aria-label="Main navigation">{navigation.map(({ to, label, icon: Icon }) =>
        <NavLink to={to} end={to === '/'} key={to}><Icon size={19} />{label}</NavLink>,
      )}</nav>
      <div className="account">
        <span className="avatar" aria-hidden="true">{data.profile.name.slice(0, 1).toUpperCase()}</span>
        <div><strong>{data.profile.name}</strong><small>{session.user.email}</small></div>
        <button type="button" className="icon-button" aria-label="Sign out" title="Sign out" onClick={signOut}><LogOut size={18} /></button>
      </div>
    </aside>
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
        <Route path="/settings" element={<div className="page-stack">
          <Header title="Settings" description="Manage the availability used for new plans." />
          <ProfileForm profile={data.profile} onSaved={profile => setData({ ...data, profile })} />
        </div>} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </main>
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

createRoot(document.getElementById('root')).render(<StrictMode><BrowserRouter><App /></BrowserRouter></StrictMode>)
