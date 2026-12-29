import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import {
  Check, CheckCircle2, Copy, Flame, Loader2, MessageSquare, Mic, Pause, Play, RefreshCw,
  RotateCcw, Send, Shield, Square, Trash2, UserPlus, Users, Volume2, X,
} from 'lucide-react'
import { api, displayDate } from './data'
import { ErrorNotice } from './forms'

const MAX_SECONDS = 20
const MAX_BYTES = 500_000

function recorderType() {
  if (typeof MediaRecorder === 'undefined') return null
  return ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg;codecs=opus']
    .find(type => MediaRecorder.isTypeSupported(type)) ?? null
}

function blobToBase64(blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onloadend = () => {
      const result = String(reader.result || '')
      resolve(result.includes(',') ? result.split(',')[1] : result)
    }
    reader.onerror = () => reject(new Error('Could not read recorded audio.'))
    reader.readAsDataURL(blob)
  })
}

function VoiceMessagePlayer({ message }) {
  const [status, setStatus] = useState('idle') // idle | loading | playing | paused | ended | error
  const [error, setError] = useState('')
  const playerRef = useRef(null)
  const urlRef = useRef(null)

  useEffect(() => () => {
    playerRef.current?.pause()
    if (urlRef.current) URL.revokeObjectURL(urlRef.current)
  }, [])

  async function play({ replay = false } = {}) {
    setError('')
    try {
      if (!replay && status === 'paused' && playerRef.current) {
        await playerRef.current.play()
        return
      }
      if (!urlRef.current) {
        setStatus('loading')
        const data = await api(`/buddy/messages/${message.id}/audio`)
        const bytes = Uint8Array.from(atob(data.audio_data), c => c.charCodeAt(0))
        urlRef.current = URL.createObjectURL(new Blob([bytes], { type: data.audio_mime || 'audio/webm' }))
      }
      if (playerRef.current) {
        playerRef.current.pause()
        playerRef.current.currentTime = 0
      }
      const audio = new Audio(urlRef.current)
      audio.onplay = () => setStatus('playing')
      audio.onpause = () => setStatus(prev => (audio.ended ? prev : 'paused'))
      audio.onended = () => setStatus('ended')
      audio.onerror = () => { setStatus('error'); setError('Could not play audio.') }
      playerRef.current = audio
      await audio.play()
    } catch (failure) {
      setStatus('error')
      setError(failure.message || 'Could not load voice message.')
    }
  }

  return (
    <li className="buddy-message-row">
      <div className="buddy-message-meta">
        <strong>Encouragement voice note</strong>
        <small className="muted tabular">
          {displayDate(String(message.created_at).slice(0, 10))} · {message.duration_seconds || 0}s
        </small>
        {error && <span className="audio-error" role="alert">{error}</span>}
      </div>
      <div className="actions">
        <span className={`pill ${message.delivery_status === 'played' ? 'done' : 'status-pending'}`}>
          {message.delivery_status}
        </span>
        {status === 'loading' ? (
          <button type="button" className="button secondary" disabled>
            <Loader2 size={14} className="spin" /> Loading…
          </button>
        ) : status === 'playing' ? (
          <>
            <button type="button" className="button secondary" onClick={() => playerRef.current?.pause()} aria-label="Pause voice note">
              <Pause size={14} /> Pause
            </button>
            <button type="button" className="icon-button" onClick={() => play({ replay: true })} aria-label="Replay voice note" title="Replay">
              <RotateCcw size={15} />
            </button>
          </>
        ) : status === 'paused' ? (
          <>
            <button type="button" className="button secondary" onClick={() => play()} aria-label="Resume voice note">
              <Play size={14} /> Resume
            </button>
            <button type="button" className="icon-button" onClick={() => play({ replay: true })} aria-label="Replay voice note" title="Replay">
              <RotateCcw size={15} />
            </button>
          </>
        ) : status === 'ended' ? (
          <button type="button" className="button secondary" onClick={() => play({ replay: true })} aria-label="Replay voice note">
            <RotateCcw size={14} /> Replay
          </button>
        ) : (
          <button type="button" className="button secondary" onClick={() => play()} aria-label="Play voice note">
            <Volume2 size={14} /> Play
          </button>
        )}
      </div>
    </li>
  )
}

function VoiceNudgeRecorder({ recipientId, nudgeId, onSent }) {
  const [state, setState] = useState('idle') // idle | recording | preview | uploading | sent
  const [seconds, setSeconds] = useState(0)
  const [blob, setBlob] = useState(null)
  const [previewUrl, setPreviewUrl] = useState('')
  const [error, setError] = useState('')
  const sessionRef = useRef(null)
  const timerRef = useRef(null)

  useEffect(() => () => {
    clearInterval(timerRef.current)
    sessionRef.current?.stream?.getTracks().forEach(t => t.stop())
    if (previewUrl) URL.revokeObjectURL(previewUrl)
  }, [previewUrl])

  async function start() {
    setError('')
    const mime = recorderType()
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia || !mime) {
      setError('Recording requires a current browser on HTTPS or localhost.')
      return
    }
    let stream
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }) } catch {
      setError('Microphone permission denied. Allow microphone access and try again.')
      return
    }
    const chunks = []
    const media = new MediaRecorder(stream, { mimeType: mime })
    const started = Date.now()
    sessionRef.current = { media, stream, started }
    media.ondataavailable = e => e.data.size && chunks.push(e.data)
    media.onstop = () => {
      clearInterval(timerRef.current)
      stream.getTracks().forEach(t => t.stop())
      const elapsed = Math.min(MAX_SECONDS, Math.max(1, Math.round((Date.now() - started) / 1000)))
      const recorded = new Blob(chunks, { type: mime.split(';')[0] })
      if (recorded.size < 500) { setState('idle'); setError('Recording too short. Try again.'); return }
      if (recorded.size > MAX_BYTES) { setState('idle'); setError('Recording is too large. Keep it under 20 seconds.'); return }
      setSeconds(elapsed)
      setBlob(recorded)
      setPreviewUrl(URL.createObjectURL(recorded))
      setState('preview')
    }
    media.start()
    setSeconds(0)
    setState('recording')
    timerRef.current = setInterval(() => {
      const elapsed = Math.floor((Date.now() - started) / 1000)
      setSeconds(elapsed)
      if (elapsed >= MAX_SECONDS) media.stop()
    }, 250)
  }

  function stop() {
    if (sessionRef.current?.media?.state === 'recording') sessionRef.current.media.stop()
  }

  function discard() {
    if (previewUrl) URL.revokeObjectURL(previewUrl)
    setPreviewUrl('')
    setBlob(null)
    setSeconds(0)
    setState('idle')
    setError('')
  }

  async function send() {
    if (!blob) return
    setState('uploading')
    setError('')
    try {
      const audio_data = await blobToBase64(blob)
      await api('/buddy/messages', 'POST', {
        recipient_id: recipientId,
        nudge_id: nudgeId || null,
        audio_mime: blob.type || 'audio/webm',
        audio_data,
        duration_seconds: seconds,
      })
      discard()
      setState('sent')
      if (onSent) await onSent()
    } catch (failure) {
      setState('preview')
      setError(failure.message)
    }
  }

  return (
    <div className="buddy-recorder">
      <div className="buddy-recorder-head">
        <div>
          <h4>Send voice encouragement</h4>
          <small className="muted">Private audio note (max {MAX_SECONDS}s). No autoplay.</small>
        </div>
        {state === 'idle' || state === 'sent' ? (
          <button type="button" className="button primary" onClick={start}>
            <Mic size={15} /> Record note
          </button>
        ) : state === 'recording' ? (
          <button type="button" className="button danger recording" onClick={stop}>
            <Square size={14} /> Stop · <span className="tabular">{seconds}s</span>
          </button>
        ) : null}
      </div>

      {state === 'sent' && <p className="notice success" role="status">Voice encouragement delivered.</p>}

      {(state === 'preview' || state === 'uploading') && (
        <div className="stack">
          {previewUrl && <audio controls src={previewUrl} style={{ width: '100%' }} />}
          <div className="actions">
            <button type="button" className="button primary" disabled={state === 'uploading'} onClick={send}>
              <Send size={14} /> {state === 'uploading' ? 'Sending…' : 'Send voice note'}
            </button>
            <button type="button" className="button secondary" disabled={state === 'uploading'} onClick={discard}>
              <Trash2 size={14} /> Discard
            </button>
          </div>
        </div>
      )}

      <ErrorNotice message={error} />
    </div>
  )
}

function formatChatTime(iso) {
  if (!iso) return ''
  try {
    return new Intl.DateTimeFormat('en', {
      month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit',
    }).format(new Date(iso))
  } catch {
    return String(iso).slice(0, 16)
  }
}

function BuddyTextChat({ peerId, peerLabel, currentUserId }) {
  const [messages, setMessages] = useState([])
  const [text, setText] = useState('')
  const [loading, setLoading] = useState(true)
  const [sending, setSending] = useState(false)
  const [error, setError] = useState('')
  const endRef = useRef(null)

  const load = useCallback(async () => {
    if (!peerId) return
    setError('')
    try {
      const rows = await api(`/buddy/chat/${peerId}`)
      setMessages(rows || [])
    } catch (failure) {
      setError(failure.message)
      setMessages([])
    } finally {
      setLoading(false)
    }
  }, [peerId])

  useEffect(() => {
    setLoading(true)
    void load()
  }, [load])

  useEffect(() => {
    endRef.current?.scrollIntoView?.({ block: 'nearest' })
  }, [messages])

  async function submit(event) {
    event?.preventDefault?.()
    const clean = text.trim()
    if (!clean || sending) return
    setSending(true)
    setError('')
    try {
      await api('/buddy/chat', 'POST', { recipient_id: peerId, message_text: clean })
      setText('')
      await load()
    } catch (failure) {
      setError(failure.message)
    } finally {
      setSending(false)
    }
  }

  return (
    <div className="buddy-chat">
      <div className="section-title">
        <h4><MessageSquare size={15} style={{ display: 'inline', verticalAlign: '-2px', marginRight: 6 }} />Chat with {peerLabel}</h4>
        <button type="button" className="text-button" disabled={loading || sending} onClick={load} aria-label="Refresh chat">
          <RefreshCw size={13} className={loading ? 'spin' : ''} /> Refresh
        </button>
      </div>

      <div className="buddy-chat-log" role="log" aria-live="polite" aria-label={`Text chat with ${peerLabel}`}>
        {loading && !messages.length ? (
          <p className="muted" role="status">Loading messages…</p>
        ) : !messages.length ? (
          <p className="muted">No text messages yet. Say hello or share a quick check-in.</p>
        ) : (
          messages.map(msg => {
            const mine = String(msg.sender_id) === String(currentUserId)
            return (
              <div key={msg.id} className={`buddy-chat-bubble ${mine ? 'sent' : 'received'}`}>
                <p>{msg.message_text}</p>
                <small className="buddy-chat-time tabular">{formatChatTime(msg.created_at)}</small>
              </div>
            )
          })
        )}
        <div ref={endRef} />
      </div>

      <ErrorNotice message={error} />

      <form className="buddy-chat-form" onSubmit={submit}>
        <textarea
          rows="2"
          maxLength={1000}
          value={text}
          disabled={sending}
          placeholder="Write a message… (Enter to send, Shift+Enter for new line)"
          onChange={e => setText(e.target.value)}
          onKeyDown={e => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault()
              void submit(e)
            }
          }}
        />
        <button type="submit" className="button primary" disabled={sending || !text.trim()} aria-label="Send message">
          <Send size={15} /> {sending ? 'Sending…' : 'Send'}
        </button>
      </form>
    </div>
  )
}

function SharedBuddyCard({ dashboard, currentUserId, pendingNudge, onDismissNudge, onMessageSent }) {
  const hasCompletion = !!dashboard.completion_summary
  const hasStreak = dashboard.share_streak && dashboard.streak_days !== null
  const hasTasks = !!dashboard.share_today_tasks
  const hasAny = hasCompletion || hasStreak || hasTasks
  const pct = hasCompletion && dashboard.completion_summary.total > 0
    ? Math.round((dashboard.completion_summary.completed / dashboard.completion_summary.total) * 100)
    : 0

  return (
    <section className="panel stack buddy-dashboard-card" aria-label={`Shared dashboard for ${dashboard.owner_name}`}>
      <div className="buddy-card-header">
        <div className="buddy-identity">
          <span className="avatar buddy-avatar" aria-hidden="true">
            {(dashboard.owner_name || 'S').slice(0, 1).toUpperCase()}
          </span>
          <div>
            <h2>{dashboard.owner_name}</h2>
            <small className="muted">
              Read-only view · Updated {dashboard.last_updated_at ? displayDate(String(dashboard.last_updated_at).slice(0, 10)) : 'recently'}
            </small>
          </div>
        </div>
        <span className="pill done">Connected</span>
      </div>

      {!hasAny ? (
        <p className="notice" role="status">The owner has not enabled any information for sharing.</p>
      ) : (
        <div className="stack">
          {(hasCompletion || hasStreak) && (
            <div className="buddy-metrics-grid">
              {hasCompletion && (
                <div className="buddy-metric-card">
                  <div className="buddy-metric-top">
                    <span className="muted">Today’s completion</span>
                    <CheckCircle2 size={16} className="buddy-accent-icon" />
                  </div>
                  <div className="buddy-metric-value tabular">
                    <strong>{pct}%</strong>
                    <small className="muted">
                      {dashboard.completion_summary.completed} / {dashboard.completion_summary.total} tasks
                    </small>
                  </div>
                  <progress value={dashboard.completion_summary.completed} max={dashboard.completion_summary.total || 1} aria-label="Today's completion" />
                </div>
              )}

              {hasStreak && (
                <div className="buddy-metric-card buddy-streak-card">
                  <div className="buddy-metric-top">
                    <span className="muted">Current streak</span>
                    <Flame size={16} className="buddy-streak-icon" />
                  </div>
                  <div className="buddy-metric-value tabular">
                    <strong>{dashboard.streak_days}d</strong>
                    <small className="muted">consecutive active day{dashboard.streak_days === 1 ? '' : 's'}</small>
                  </div>
                </div>
              )}
            </div>
          )}

          {hasTasks && (
            <div className="stack">
              <div className="section-title">
                <h4>Today’s shared tasks</h4>
                <small className="muted tabular">{dashboard.today_tasks?.length || 0} task{(dashboard.today_tasks?.length || 0) === 1 ? '' : 's'}</small>
              </div>
              {dashboard.today_tasks?.length ? (
                <ul className="buddy-task-list">
                  {dashboard.today_tasks.map((t, i) => (
                    <li className="buddy-task-row" key={i}>
                      <span className={`buddy-task-title ${t.status === 'completed' ? 'struck' : ''}`} title={t.title}>
                        {t.title}
                      </span>
                      <span className="buddy-task-badges">
                        {t.priority && <span className={`pill ${t.priority}`}>{t.priority}</span>}
                        {t.status && <span className={`pill ${t.status === 'completed' ? 'done' : ''}`}>{t.status}</span>}
                        <span className="buddy-task-duration tabular">{t.estimated_minutes}m</span>
                      </span>
                    </li>
                  ))}
                </ul>
              ) : <p className="muted">No tasks scheduled today.</p>}
            </div>
          )}
        </div>
      )}

      {pendingNudge && (
        <div className="notice" role="status">
          <div className="section-title">
            <span>
              <strong>Missed-day nudge:</strong> {dashboard.owner_name} missed two consecutive days ending {displayDate(pendingNudge.trigger_date)}.
            </span>
            <button type="button" className="text-button" onClick={() => onDismissNudge(pendingNudge.id)}>
              Dismiss
            </button>
          </div>
        </div>
      )}

      <VoiceNudgeRecorder recipientId={dashboard.owner_id} nudgeId={pendingNudge?.id} onSent={onMessageSent} />
      <BuddyTextChat peerId={dashboard.owner_id} peerLabel={dashboard.owner_name} currentUserId={currentUserId} />
    </section>
  )
}

export function BuddyInviteAccept() {
  const { token } = useParams()
  const navigate = useNavigate()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [accepted, setAccepted] = useState(false)

  async function accept() {
    setBusy(true)
    setError('')
    try {
      await api('/buddy/accept', 'POST', { token })
      setAccepted(true)
      setTimeout(() => navigate('/buddy'), 700)
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="page-stack" style={{ maxWidth: 520, margin: '2rem auto' }}>
      <section className="panel stack">
        <span className="tile-icon"><Users size={22} /></span>
        <h1>Accountability Buddy Invite</h1>
        <p className="muted">
          Accepting gives you a read-only view of only what your friend explicitly enables (today’s tasks, completion status, or streak). You cannot edit their goals or tasks.
        </p>
        <ErrorNotice message={error} />
        {accepted ? (
          <p className="notice success" role="status">Invitation accepted! Opening your Buddy dashboard…</p>
        ) : (
          <div className="actions">
            <button type="button" className="button primary" disabled={busy} onClick={accept}>
              <Check size={16} /> {busy ? 'Accepting…' : 'Accept invitation'}
            </button>
            <Link to="/" className="button secondary">Cancel</Link>
          </div>
        )}
      </section>
    </div>
  )
}

const PERMISSION_ITEMS = [
  ['share_today_tasks', "Today's tasks", 'Shows titles, durations, and priorities for tasks scheduled today.'],
  ['share_completion_status', 'Task completion status', 'Shows completed / total count, completion percentage, and progress bar.'],
  ['share_streak', 'Current streak', 'Shows your consecutive active day streak count.'],
]

export function BuddyPage({ currentUserId }) {
  const [overview, setOverview] = useState(null)
  const [dashboards, setDashboards] = useState([])
  const [nudges, setNudges] = useState([])
  const [inviteModal, setInviteModal] = useState(null)
  const [copied, setCopied] = useState(false)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const load = useCallback(async () => {
    setError('')
    try {
      const [ov, conn, nd] = await Promise.all([
        api('/buddy'),
        api('/buddy/connections'),
        api('/buddy/nudges'),
      ])
      setOverview(ov)
      setNudges(nd || [])
      if (conn?.length) {
        const results = await Promise.allSettled(conn.map(c => api(`/buddy/dashboard/${c.owner_id}`)))
        setDashboards(results.filter(r => r.status === 'fulfilled' && r.value).map(r => r.value))
      } else {
        setDashboards([])
      }
    } catch (failure) {
      setError(failure.message)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { void load() }, [load])

  async function createInvite() {
    setBusy('invite')
    setError('')
    setNotice('')
    try {
      const res = await api('/buddy/invite', 'POST')
      setInviteModal({ ...res, url: `${window.location.origin}${res.invite_path}` })
      setCopied(false)
      await load()
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy('')
    }
  }

  async function revoke() {
    if (!window.confirm('Revoke access and disconnect your accountability buddy immediately?')) return
    setBusy('revoke')
    setError('')
    setNotice('')
    try {
      await api('/buddy/revoke', 'POST')
      setInviteModal(null)
      setDashboards([])
      setNudges([])
      setOverview(prev => prev ? { ...prev, buddy: null, received_messages: [] } : null)
      setNotice('Buddy access revoked immediately.')
      await load()
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy('')
    }
  }

  async function toggleSetting(key) {
    if (!overview?.settings) return
    setBusy(`setting-${key}`)
    setError('')
    try {
      const next = {
        share_today_tasks: overview.settings.share_today_tasks,
        share_completion_status: overview.settings.share_completion_status,
        share_streak: overview.settings.share_streak,
        [key]: !overview.settings[key],
      }
      const saved = await api('/buddy/settings', 'PUT', next)
      setOverview(prev => ({ ...prev, settings: saved }))
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy('')
    }
  }

  async function checkNudges() {
    setBusy('nudge-check')
    setError('')
    setNotice('')
    try {
      const res = await api('/buddy/nudges/evaluate', 'POST')
      if (res.created) setNotice('Missed-day nudge created for your buddy.')
      else setNotice(`No new nudge needed (${res.reason.replaceAll('_', ' ')}).`)
      await load()
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy('')
    }
  }

  async function dismissNudge(id) {
    setBusy(`dismiss-${id}`)
    setError('')
    try {
      await api(`/buddy/nudges/${id}/dismiss`, 'POST')
      await load()
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy('')
    }
  }

  const buddy = overview?.buddy
  const settings = overview?.settings

  return (
    <div className="page-stack">
      <header className="page-heading">
        <div>
          <h1>Accountability Buddy</h1>
          <p>See everything your buddy shares with you on one page, and control what you share in return.</p>
        </div>
        <button type="button" className="button secondary" disabled={loading} onClick={load}>
          <RefreshCw size={15} className={loading ? 'spin' : ''} /> Refresh
        </button>
      </header>

      <ErrorNotice message={error} />
      {notice && <p className="notice success" role="status">{notice}</p>}

      {loading && !overview && <p className="muted" role="status">Loading Accountability Buddy…</p>}

      {/* 1. Single-page Buddy View: all owner-approved info visible immediately */}
      {dashboards.length > 0 && (
        <div className="stack">
          {dashboards.map(dash => (
            <SharedBuddyCard
              key={dash.owner_id}
              dashboard={dash}
              currentUserId={currentUserId}
              pendingNudge={nudges.find(n => n.owner_id === dash.owner_id && n.status === 'pending')}
              onDismissNudge={dismissNudge}
              onMessageSent={load}
            />
          ))}
        </div>
      )}

      {/* 2. Owner Management: Connection, Privacy Toggles, Received Voice Notes (only when connected) */}
      {overview && (
        <div className={buddy?.invitation_status === 'accepted' ? 'buddy-owner-grid' : 'stack'}>
          <section className="panel stack">
            <div className="section-title">
              <div>
                <h3><Users size={17} style={{ display: 'inline', verticalAlign: '-3px', marginRight: 6 }} />Your buddy connection</h3>
                <p className="muted">One trusted buddy at a time. Single-use invite links expire in 48 hours.</p>
              </div>
              {buddy?.invitation_status && buddy.invitation_status !== 'revoked' && (
                <span className={`pill status-${buddy.invitation_status === 'accepted' ? 'approved' : 'pending'}`}>
                  {buddy.invitation_status}
                </span>
              )}
            </div>

            {buddy?.invitation_status === 'accepted' ? (
              <div className="actions">
                <button type="button" className="button secondary" disabled={!!busy} onClick={checkNudges}>
                  Check missed-day nudge
                </button>
                <button type="button" className="button danger" disabled={!!busy} onClick={revoke}>
                  <X size={15} /> Remove buddy
                </button>
              </div>
            ) : buddy?.invitation_status === 'pending' ? (
              <div className="stack">
                <p className="muted">Invitation pending (expires {displayDate(String(buddy.expires_at).slice(0, 10))}).</p>
                <div className="actions">
                  <button type="button" className="button secondary" disabled={!!busy} onClick={createInvite}>
                    <UserPlus size={15} /> Regenerate link
                  </button>
                  <button type="button" className="button danger" disabled={!!busy} onClick={revoke}>
                    <X size={15} /> Revoke
                  </button>
                </div>
              </div>
            ) : (
              <div className="empty" style={{ padding: '20px 10px' }}>
                <span className="tile-icon"><Users size={21} /></span>
                <h3>You're not currently connected to an accountability buddy.</h3>
                <p>Invite a trusted friend to start sharing your progress.</p>
                <button type="button" className="button primary" disabled={!!busy} onClick={createInvite}>
                  <UserPlus size={15} /> {busy === 'invite' ? 'Generating…' : 'Invite a Buddy'}
                </button>
              </div>
            )}

            {inviteModal && (
              <div className="action-preview stack" role="dialog" aria-label="Buddy invitation link">
                <div className="section-title">
                  <strong>Share this invite link</strong>
                  <button type="button" className="icon-button" aria-label="Close invite box" onClick={() => setInviteModal(null)}>
                    <X size={16} />
                  </button>
                </div>
                <input type="text" readOnly value={inviteModal.url} onFocus={e => e.target.select()} />
                <div className="actions">
                  <button type="button" className="button primary" onClick={() => {
                    navigator.clipboard?.writeText(inviteModal.url)
                    setCopied(true)
                  }}>
                    {copied ? <><Check size={15} /> Copied</> : <><Copy size={15} /> Copy link</>}
                  </button>
                  <small className="muted">Single-use · Sign-in required to accept.</small>
                </div>
              </div>
            )}

            {settings && (
              <div className="buddy-permissions">
                <div className="section-title">
                  <h4><Shield size={15} style={{ display: 'inline', verticalAlign: '-2px', marginRight: 6 }} />What you share</h4>
                  <small className="muted">Updates immediately</small>
                </div>
                <ul className="buddy-toggle-list">
                  {PERMISSION_ITEMS.map(([key, title, desc]) => {
                    const enabled = !!settings[key]
                    return (
                      <li className="buddy-toggle-row" key={key}>
                        <div>
                          <strong>{title}</strong>
                          <small className="muted">{desc}</small>
                        </div>
                        <button
                          type="button"
                          role="switch"
                          aria-checked={enabled}
                          aria-label={title}
                          disabled={!!busy}
                          className={`buddy-switch ${enabled ? 'on' : ''}`}
                          onClick={() => toggleSetting(key)}
                        >
                          <span />
                        </button>
                      </li>
                    )
                  })}
                </ul>
              </div>
            )}
          </section>

          {buddy?.invitation_status === 'accepted' && (
            <div className="stack">
              <section className="panel stack">
                <div>
                  <h3><Volume2 size={17} style={{ display: 'inline', verticalAlign: '-3px', marginRight: 6 }} />Received voice notes</h3>
                  <p className="muted">Encouragement messages sent by your accountability buddy.</p>
                </div>
                {overview.received_messages?.length ? (
                  <ul className="buddy-message-list">
                    {overview.received_messages.map(msg => <VoiceMessagePlayer key={msg.id} message={msg} />)}
                  </ul>
                ) : (
                  <div className="empty" style={{ padding: '18px 8px' }}>
                    <span className="tile-icon"><Mic size={19} /></span>
                    <p>No voice notes received yet.</p>
                  </div>
                )}
              </section>
              {buddy.buddy_user_id && (
                <section className="panel">
                  <BuddyTextChat peerId={buddy.buddy_user_id} peerLabel="your buddy" currentUserId={currentUserId} />
                </section>
              )}
            </div>
          )}
        </div>
      )}

      {!loading && overview && dashboards.length === 0 && (
        <section className="panel empty">
          <span className="tile-icon"><Users size={21} /></span>
          <h3>Not viewing a friend’s dashboard yet</h3>
          <p>When a friend shares their Accountability Buddy invite link with you and you accept it while signed in, their approved progress will appear right here.</p>
        </section>
      )}
    </div>
  )
}
