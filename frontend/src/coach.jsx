import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Check, Mic, Send, Target, Volume2, X } from 'lucide-react'
import { api } from './data'
import { ErrorNotice } from './forms'
import { ProposalCard } from './recovery'

const LANGUAGES = ['Hinglish', 'Hindi', 'English', 'Gujarati']
const MAX_SECONDS = 20
const MAX_BYTES = 1_000_000
const STORE = 'sankalp-coach'
const audioCache = new Map()

function recorderType() {
  if (typeof MediaRecorder === 'undefined') return null
  return ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg;codecs=opus']
    .find(type => MediaRecorder.isTypeSupported(type)) ?? null
}

function micError(failure) {
  if (failure?.name === 'NotAllowedError' || failure?.name === 'SecurityError')
    return 'Microphone permission was denied. Allow it in your browser settings, or type your message.'
  if (failure?.name === 'NotFoundError') return 'No microphone was found. You can type your message instead.'
  return 'The microphone could not start. You can type your message instead.'
}

export function Coach({ profile, onChanged }) {
  const navigate = useNavigate()
  const [language, setLanguage] = useState(LANGUAGES.includes(profile.language) ? profile.language : 'Hinglish')
  const [messages, setMessages] = useState(() => {
    try { return JSON.parse(sessionStorage.getItem(STORE)) ?? [] } catch { return [] }
  })
  const [text, setText] = useState('')
  const [fromVoice, setFromVoice] = useState(false)
  const [busy, setBusy] = useState('')
  const [seconds, setSeconds] = useState(0)
  const [error, setError] = useState('')
  const recorder = useRef(null)
  const session = useRef(null)  // the one active recording: { media, stream, started, discard, failed }
  const timer = useRef(null)
  const autoStop = useRef(null)
  const player = useRef(null)
  const end = useRef(null)

  useEffect(() => { sessionStorage.setItem(STORE, JSON.stringify(messages.slice(-20))) }, [messages])
  useEffect(() => { end.current?.scrollIntoView?.({ block: 'nearest' }) }, [messages, busy])
  useEffect(() => {
    // Stop recording if the user switches tab/app mid-recording; timers may be throttled while hidden.
    const onHidden = () => { if (document.hidden) stopRecording() }
    document.addEventListener('visibilitychange', onHidden)
    return () => {
      document.removeEventListener('visibilitychange', onHidden)
      clearInterval(timer.current); clearTimeout(autoStop.current)
      stopRecording(true)
    }
  }, [])

  async function startRecording() {
    if (busy || session.current) return
    setError('')
    const type = recorderType()
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia || !type) {
      setError('Voice recording needs a current browser on HTTPS or localhost. You can type instead.')
      return
    }
    const current = { discard: false, failed: false }
    session.current = current
    setBusy('starting')
    const reset = message => {
      if (session.current === current) session.current = null
      setBusy('')
      if (message) setError(message)
    }
    let stream
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }) } catch (failure) {
      reset(micError(failure))
      return
    }
    if (current.discard) { stream.getTracks().forEach(track => track.stop()); reset(); return }  // cancelled while starting
    let media
    try { media = new MediaRecorder(stream, { mimeType: type }) } catch {
      stream.getTracks().forEach(track => track.stop())
      reset('The microphone could not start. You can type your message instead.')
      return
    }
    const chunks = []
    Object.assign(current, { media, stream })
    media.ondataavailable = event => event.data.size && chunks.push(event.data)
    media.onerror = () => {
      current.failed = true
      if (media.state !== 'inactive') media.stop()
    }
    media.onstop = () => {  // fires once per recorder, so audio is sent at most once
      stream.getTracks().forEach(track => track.stop())
      clearInterval(timer.current)
      clearTimeout(autoStop.current)
      setSeconds(0)
      if (current.failed) return reset('Recording failed. Try again, or type your message.')
      if (current.discard) return reset()
      if (session.current === current) session.current = null
      void upload(new Blob(chunks, { type: type.split(';')[0] }), (Date.now() - current.started) / 1000)
    }
    recorder.current = media
    media.start()
    current.started = Date.now()
    setBusy('recording')
    setSeconds(0)
    autoStop.current = setTimeout(() => stopRecording(), MAX_SECONDS * 1000)  // hard stop at exactly 20 s
    timer.current = setInterval(() => {
      const elapsed = Math.floor((Date.now() - current.started) / 1000)
      setSeconds(elapsed)
      if (elapsed >= MAX_SECONDS) stopRecording()
    }, 250)
  }

  // Stop and send; with discard=true, stop and throw the audio away. Safe to call repeatedly.
  function stopRecording(discard = false) {
    const current = session.current
    if (!current) return
    if (discard || !current.media) current.discard = true  // a tap while the mic is starting cancels
    if (current.media?.state === 'recording') current.media.stop()
  }

  async function upload(blob, duration) {
    if (duration < 0.7 || blob.size < 1000) { setBusy(''); setError('The recording was too short. Tap the mic, speak, then tap again to stop.'); return }
    if (blob.size > MAX_BYTES || duration > MAX_SECONDS + 1) { setBusy(''); setError('The recording is too long. Keep it under 20 seconds.'); return }
    setBusy('transcribing')
    try {
      const result = await api(`/voice/transcribe?language=${language}`, 'POST', blob)
      setText(result.transcript)
      setFromVoice(true)
    } catch (failure) {
      setError(`${failure.message} Your typed messages still work.`)
    } finally {
      setBusy('')
    }
  }

  async function send(event) {
    event.preventDefault()
    const content = text.trim()
    if (!content || busy) return
    const next = [...messages, { role: 'user', content }]
    setMessages(next)
    setText('')
    setFromVoice(false)
    setBusy('thinking')
    setError('')
    try {
      const recent = next.slice(-6).map(({ role, content: body }) => ({ role, content: body }))
      while (recent[0]?.role === 'assistant') recent.shift()
      const result = await api('/coach/action', 'POST', { language, messages: recent })
      setMessages([...next, {
        role: 'assistant',
        content: result.reply,
        language,
        action: result.action,
        status: result.status,
        pendingAction: result.pending_action,
        proposal: result.proposal,
        progress: result.progress,
        candidates: result.candidates,
      }])
    } catch (failure) {
      setError(`${failure.message} Your goals and planner still work.`)
    } finally {
      setBusy('')
    }
  }

  function updateMessage(index, patch) {
    setMessages(current => current.map((msg, i) => (i === index ? { ...msg, ...patch } : msg)))
  }

  async function confirmAction(message, index) {
    const action = message.pendingAction
    if (!action || busy) return
    setBusy(`action-${index}`)
    setError('')
    try {
      if (action.type === 'create_goal') {
        await api('/goals', 'POST', action.payload)
      } else if (action.type === 'create_task') {
        await api('/tasks', 'POST', action.payload)
      } else if (action.type === 'complete_task') {
        await api(`/tasks/${action.task_id}`, 'PUT', action.payload)
      }
      if (onChanged) await onChanged()
      updateMessage(index, { status: 'confirmed' })
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy('')
    }
  }

  function rejectAction(index) {
    updateMessage(index, { status: 'rejected' })
  }

  function pickCandidate(message, index, candidate) {
    if (message.action === 'complete_task') {
      updateMessage(index, {
        status: 'preview',
        candidates: undefined,
        pendingAction: {
          type: 'complete_task',
          task_id: candidate.id,
          payload: {
            goal_id: candidate.goal_id,
            title: candidate.title,
            scheduled_date: candidate.scheduled_date,
            estimated_minutes: candidate.estimated_minutes,
            priority: candidate.priority || 'medium',
            status: 'completed',
          },
          summary: `Mark “${candidate.title}” as completed`,
        },
      })
    } else if (message.action === 'create_task') {
      setText(`Add task to ${candidate.title}: `)
    } else if (message.action === 'propose_reschedule') {
      setText(`Propose a recovery plan for goal ${candidate.title}`)
    }
  }

  async function regenerateProposal(index, oldProposal) {
    setBusy(`regen-${index}`)
    setError('')
    try {
      const next = await api('/schedule/propose', 'POST', {
        tomorrow_minutes: oldProposal.tomorrow_minutes,
        reason: oldProposal.reason || '',
      })
      updateMessage(index, { proposal: next })
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy('')
    }
  }

  async function play(message, index) {
    setError('')
    const key = `${message.language ?? language}|${message.content}`
    try {
      if (!audioCache.has(key)) {
        setBusy(`audio-${index}`)
        const { audio } = await api('/voice/speak', 'POST', { language: message.language ?? language, text: message.content })
        const bytes = Uint8Array.from(atob(audio), c => c.charCodeAt(0))
        audioCache.set(key, URL.createObjectURL(new Blob([bytes], { type: 'audio/wav' })))
      }
      player.current?.pause()
      player.current = new Audio(audioCache.get(key))
      await player.current.play()
    } catch (failure) {
      setError(failure?.name === 'NotAllowedError' ? 'The browser blocked playback. Tap Play again.' : `${failure.message} Read the text reply instead.`)
    } finally {
      setBusy('')
    }
  }

  function useAsGoal(content) {
    const clean = content.trim()
    navigate('/goals/new', { state: { draft: { title: clean.slice(0, 120), description: clean.length > 120 ? clean.slice(0, 1000) : '' } } })
  }

  const recording = busy === 'recording'
  const micActive = recording || busy === 'starting'
  return <div className="page-stack coach">
    <div className="section-title">
      <div className="stack coach-head"><h1>Voice coach</h1><p className="muted">Type, or tap the mic to record up to {MAX_SECONDS} seconds. Tap again to stop. Audio plays only when you press Play.</p></div>
      <label className="coach-language">Language<select value={language} disabled={!!busy} onChange={event => setLanguage(event.target.value)}>
        {LANGUAGES.map(name => <option key={name}>{name}</option>)}
      </select></label>
    </div>
    <section className="panel chat-log" aria-label="Conversation" aria-live="polite">
      {!messages.length && <p className="muted">Tell the coach what you keep putting off, or describe a goal you want to plan.</p>}
      {messages.map((message, index) => <div className={`bubble ${message.role}`} key={index}>
        <p>{message.content}</p>
        {message.pendingAction && <div className="action-preview stack">
          <strong>{message.pendingAction.summary}</strong>
          {message.status === 'preview' && <div className="actions">
            <button type="button" className="button primary" disabled={!!busy} onClick={() => confirmAction(message, index)}>
              <Check size={15} />{busy === `action-${index}` ? 'Saving…' : 'Confirm'}
            </button>
            <button type="button" className="button secondary" disabled={!!busy} onClick={() => rejectAction(index)}>
              <X size={15} />Reject
            </button>
          </div>}
          {message.status === 'confirmed' && <p className="notice" role="status">Saved to your planner.</p>}
          {message.status === 'rejected' && <p className="muted" role="status">Cancelled — nothing was changed.</p>}
        </div>}
        {message.candidates?.length > 0 && <div className="candidate-list">
          {message.candidates.map(item => <button type="button" className="button secondary" key={item.id}
            disabled={!!busy} onClick={() => pickCandidate(message, index, item)}>
            {item.title}{item.scheduled_date ? ` (${item.scheduled_date})` : ''}
          </button>)}
        </div>}
        {message.progress && <div className="capacity-grid progress-grid">
          <div className="capacity-chip"><strong>{message.progress.today_done} / {message.progress.today_total}</strong><span>Today</span></div>
          <div className="capacity-chip"><strong>{message.progress.overdue_tasks}</strong><span>Overdue</span></div>
          <div className="capacity-chip"><strong>{message.progress.active_goals}</strong><span>Active goals</span></div>
          <div className="capacity-chip"><strong>{message.progress.completion_rate_pct ?? '—'}{message.progress.completion_rate_pct !== null ? '%' : ''}</strong><span>Completed</span></div>
        </div>}
        {message.proposal && <ProposalCard
          proposal={message.proposal}
          busyExternal={busy === `regen-${index}`}
          onRegenerate={() => regenerateProposal(index, message.proposal)}
          onUpdated={async updated => {
            updateMessage(index, { proposal: updated })
            if (updated.status === 'approved' && onChanged) await onChanged()
          }}
        />}
        <div className="actions">
          {message.role === 'assistant' && <button type="button" className="text-button" disabled={!!busy} onClick={() => play(message, index)}>
            <Volume2 size={15} />{busy === `audio-${index}` ? 'Preparing audio…' : 'Play'}
          </button>}
          {message.role === 'user' && <button type="button" className="text-button" disabled={!!busy} onClick={() => useAsGoal(message.content)}>
            <Target size={15} />Use as goal
          </button>}
        </div>
      </div>)}
      {busy === 'thinking' && <p className="muted" role="status">Coach is replying…</p>}
      <div ref={end} />
    </section>
    {messages.length > 0 && <button type="button" className="text-button clear-chat" disabled={!!busy} onClick={() => setMessages([])}>Clear conversation</button>}
    <form className="panel stack" onSubmit={send}>
      {fromVoice && <p className="notice" role="status">Check the transcript and edit it if needed. Nothing is sent until you press Send.</p>}
      <label>Message<textarea rows="3" maxLength={1000} value={text} placeholder="e.g. Mujhe roz 30 minute English speaking practice karni hai"
        onChange={event => setText(event.target.value)} disabled={busy === 'recording' || busy === 'transcribing'} /></label>
      <div className="actions">
        <button type="button" className={`button ${recording ? 'danger recording' : 'secondary'} mic`} aria-pressed={micActive}
          aria-label={recording ? 'Stop recording and transcribe' : busy === 'starting' ? 'Cancel starting microphone' : 'Start recording'}
          disabled={!!busy && !micActive} onClick={() => (session.current ? stopRecording() : startRecording())}>
          {recording ? <><span className="rec-dot" aria-hidden="true" />Recording · <span role="timer" aria-live="off" className="countdown">{Math.max(0, MAX_SECONDS - seconds)}s</span> · Tap to stop</>
            : busy === 'starting' ? <><Mic size={17} />Starting mic…</>
            : <><Mic size={17} />{busy === 'transcribing' ? 'Transcribing…' : 'Tap to record'}</>}
        </button>
        {recording && <button type="button" className="text-button" onClick={() => stopRecording(true)}><X size={15} />Cancel</button>}
        <button className="button primary" disabled={!!busy || !text.trim()}><Send size={16} />Send</button>
        {fromVoice && text.trim() && <button type="button" className="text-button" disabled={!!busy} onClick={() => useAsGoal(text)}><Target size={15} />Use as goal</button>}
      </div>
    </form>
    <ErrorNotice message={error} />
  </div>
}
