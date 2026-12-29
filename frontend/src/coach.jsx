import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Check, Loader2, Mic, Pause, Play, RotateCcw, Send, Square, Target, Volume2, X } from 'lucide-react'
import { COACHING_LANGUAGES, api } from './data'
import { ErrorNotice } from './forms'
import { ProposalCard } from './recovery'

const VALID_LANGUAGES = COACHING_LANGUAGES.map(l => l.value)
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
  const [language, setLanguage] = useState(VALID_LANGUAGES.includes(profile.language) ? profile.language : 'Hinglish')
  const [messages, setMessages] = useState(() => {
    try { return JSON.parse(sessionStorage.getItem(STORE)) ?? [] } catch { return [] }
  })
  const [text, setText] = useState('')
  const [fromVoice, setFromVoice] = useState(false)
  const [voiceState, setVoiceState] = useState('idle')  // 'idle' | 'recording' | 'processing' | 'completed'
  const [busy, setBusy] = useState('')
  const [seconds, setSeconds] = useState(0)
  const [error, setError] = useState('')
  const [audioState, setAudioState] = useState({ index: null, status: 'idle', error: '' })
  const recorder = useRef(null)
  const session = useRef(null)  // the one active recording: { media, stream, started, discard, failed }
  const timer = useRef(null)
  const autoStop = useRef(null)
  const player = useRef(null)
  const submitting = useRef(false)
  const textareaRef = useRef(null)
  const end = useRef(null)

  useEffect(() => {
    if (VALID_LANGUAGES.includes(profile.language)) setLanguage(profile.language)
  }, [profile.language])
  useEffect(() => { sessionStorage.setItem(STORE, JSON.stringify(messages.slice(-20))) }, [messages])
  useEffect(() => { end.current?.scrollIntoView?.({ block: 'nearest' }) }, [messages, busy])
  useEffect(() => {
    // Stop recording if the user switches tab/app mid-recording; timers may be throttled while hidden.
    const onHidden = () => { if (document.hidden) stopRecording() }
    const onKeyDown = event => {
      if (event.key === 'Escape' && session.current) stopRecording(true)
    }
    document.addEventListener('visibilitychange', onHidden)
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('visibilitychange', onHidden)
      document.removeEventListener('keydown', onKeyDown)
      clearInterval(timer.current); clearTimeout(autoStop.current)
      player.current?.pause()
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
      setVoiceState('idle')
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
    setVoiceState('recording')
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
    if (duration < 0.7 || blob.size < 1000) {
      setBusy('')
      setVoiceState('idle')
      setError('The recording was too short. Tap the mic, speak, then tap again to stop.')
      return
    }
    if (blob.size > MAX_BYTES || duration > MAX_SECONDS + 1) {
      setBusy('')
      setVoiceState('idle')
      setError('The recording is too long. Keep it under 20 seconds.')
      return
    }
    setBusy('transcribing')
    setVoiceState('processing')
    try {
      const result = await api(`/voice/transcribe?language=${language}`, 'POST', blob)
      const transcript = typeof result?.transcript === 'string' ? result.transcript.trim() : ''
      if (!transcript) {
        setVoiceState('idle')
        setError('No speech was recognized. Try speaking closer to the mic, or type your message.')
        return
      }
      setText(transcript)
      setFromVoice(true)
      setVoiceState('completed')
      setTimeout(() => textareaRef.current?.focus(), 0)
    } catch (failure) {
      setVoiceState('idle')
      setError(`${failure.message} Your typed messages still work.`)
    } finally {
      setBusy('')
    }
  }

  async function send(event) {
    event?.preventDefault?.()
    const content = text.trim()
    if (!content || busy || submitting.current) return
    submitting.current = true
    const next = [...messages, { role: 'user', content }]
    setMessages(next)
    setText('')
    setFromVoice(false)
    setVoiceState('idle')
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
      submitting.current = false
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

  function attachPlayer(audioEl, index) {
    audioEl.onplay = () => setAudioState({ index, status: 'playing', error: '' })
    audioEl.onpause = () => setAudioState(curr => (
      curr.index === index && !audioEl.ended ? { index, status: 'paused', error: '' } : curr
    ))
    audioEl.onended = () => setAudioState({ index, status: 'ended', error: '' })
    audioEl.onerror = () => setAudioState({ index, status: 'error', error: 'Audio playback failed. Read the text reply instead.' })
  }

  async function play(message, index, { replay = false } = {}) {
    setError('')
    const key = `${message.language ?? language}|${message.content}`
    try {
      // Resume existing paused player for the same message without refetching.
      if (!replay && audioState.index === index && audioState.status === 'paused' && player.current) {
        await player.current.play()
        return
      }
      if (!audioCache.has(key)) {
        setBusy(`audio-${index}`)
        setAudioState({ index, status: 'loading', error: '' })
        const response = await api('/voice/speak', 'POST', { language: message.language ?? language, text: message.content })
        const audioData = typeof response?.audio === 'string' ? response.audio.trim() : ''
        if (!audioData) throw new Error('Audio could not be generated (empty response).')
        const bytes = Uint8Array.from(atob(audioData), c => c.charCodeAt(0))
        if (!bytes.length) throw new Error('Audio could not be generated (empty audio).')
        audioCache.set(key, URL.createObjectURL(new Blob([bytes], { type: 'audio/wav' })))
      }
      if (player.current) {
        player.current.pause()
        player.current.currentTime = 0
      }
      const nextPlayer = new Audio(audioCache.get(key))
      attachPlayer(nextPlayer, index)
      player.current = nextPlayer
      await nextPlayer.play()
    } catch (failure) {
      const msg = failure?.name === 'NotAllowedError'
        ? 'The browser blocked playback. Press Play again.'
        : `${failure.message} Read the text reply instead.`
      setAudioState({ index, status: 'error', error: msg })
    } finally {
      setBusy('')
    }
  }

  function pauseAudio() {
    player.current?.pause()
  }

  function clearConversation() {
    player.current?.pause()
    player.current = null
    setAudioState({ index: null, status: 'idle', error: '' })
    setMessages([])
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
        {COACHING_LANGUAGES.map(({ value, label }) => <option key={value} value={value}>{label}</option>)}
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
          {message.role === 'assistant' && (() => {
            const isThis = audioState.index === index
            const isLoading = busy === `audio-${index}` || (isThis && audioState.status === 'loading')
            const isPlaying = isThis && audioState.status === 'playing'
            const isPaused = isThis && audioState.status === 'paused'
            const isEnded = isThis && audioState.status === 'ended'
            const otherBusy = !!busy && !isLoading
            return <>
              {isLoading ? (
                <button type="button" className="text-button" disabled aria-busy="true">
                  <Loader2 size={15} className="spin" />Generating audio…
                </button>
              ) : isPlaying ? (
                <>
                  <button type="button" className="text-button" onClick={pauseAudio} aria-label="Pause spoken response">
                    <Pause size={15} />Pause
                  </button>
                  <button type="button" className="text-button" disabled={otherBusy} onClick={() => play(message, index, { replay: true })} aria-label="Replay spoken response">
                    <RotateCcw size={15} />Replay
                  </button>
                </>
              ) : isPaused ? (
                <>
                  <button type="button" className="text-button" disabled={otherBusy} onClick={() => play(message, index)} aria-label="Resume spoken response">
                    <Play size={15} />Resume
                  </button>
                  <button type="button" className="text-button" disabled={otherBusy} onClick={() => play(message, index, { replay: true })} aria-label="Replay spoken response">
                    <RotateCcw size={15} />Replay
                  </button>
                </>
              ) : isEnded ? (
                <button type="button" className="text-button" disabled={otherBusy} onClick={() => play(message, index, { replay: true })} aria-label="Replay spoken response">
                  <RotateCcw size={15} />Replay
                </button>
              ) : (
                <button type="button" className="text-button" disabled={otherBusy} onClick={() => play(message, index)} aria-label="Play spoken response">
                  <Volume2 size={15} />Play
                </button>
              )}
              {isThis && audioState.status === 'error' && audioState.error && (
                <span className="audio-error" role="alert">{audioState.error}</span>
              )}
            </>
          })()}
          {message.role === 'user' && <button type="button" className="text-button" disabled={!!busy} onClick={() => useAsGoal(message.content)}>
            <Target size={15} />Use as goal
          </button>}
        </div>
      </div>)}
      {busy === 'thinking' && <p className="muted" role="status">Coach is replying…</p>}
      <div ref={end} />
    </section>
    {messages.length > 0 && <button type="button" className="text-button clear-chat" disabled={!!busy} onClick={clearConversation}>Clear conversation</button>}
    <form className="panel stack" onSubmit={send}>
      <div className="voice-status-row" role="status" aria-live="polite">
        <span className={`voice-badge state-${voiceState}`}>
          {voiceState === 'recording' ? <><span className="rec-dot badge-dot" aria-hidden="true" />Recording</>
            : voiceState === 'processing' ? <><Loader2 size={13} className="spin" />Processing</>
            : voiceState === 'completed' ? <><Check size={13} />Transcript ready</>
            : 'Idle · Ready to record'}
        </span>
        {voiceState === 'recording' && <small className="muted">Tap Stop when finished, or press Esc to cancel.</small>}
        {voiceState === 'processing' && <small className="muted">Transcribing your voice with Saaras…</small>}
        {voiceState === 'completed' && fromVoice && <small className="muted">Edit the text below if needed, then press Send.</small>}
      </div>
      <label>Message
        <textarea ref={textareaRef} rows="3" maxLength={1000} value={text}
          placeholder="e.g. Mujhe roz 30 minute English speaking practice karni hai"
          onChange={event => {
            setText(event.target.value)
            if (voiceState === 'completed' && !event.target.value.trim()) setVoiceState('idle')
          }}
          onKeyDown={event => {
            if ((event.ctrlKey || event.metaKey) && event.key === 'Enter' && text.trim() && !busy) {
              event.preventDefault()
              void send(event)
            }
          }}
          disabled={busy === 'recording' || busy === 'transcribing'} />
      </label>
      <div className="actions">
        <button type="button" className={`button ${recording ? 'danger recording' : 'secondary'} mic`} aria-pressed={micActive}
          aria-label={recording ? 'Stop recording and transcribe' : busy === 'starting' ? 'Cancel starting microphone' : 'Start voice recording'}
          disabled={!!busy && !micActive} onClick={() => (session.current ? stopRecording() : startRecording())}>
          {recording ? <><Square size={15} />Stop · <span role="timer" aria-live="off" className="countdown">{Math.max(0, MAX_SECONDS - seconds)}s</span></>
            : busy === 'starting' ? <><Loader2 size={16} className="spin" />Starting mic…</>
            : busy === 'transcribing' ? <><Loader2 size={16} className="spin" />Processing…</>
            : <><Mic size={17} />Record</>}
        </button>
        {recording && <button type="button" className="text-button" onClick={() => stopRecording(true)} aria-label="Cancel recording"><X size={15} />Cancel</button>}
        <button className="button primary" disabled={!!busy || !text.trim()} aria-label="Send message"><Send size={16} />{busy === 'thinking' ? 'Sending…' : 'Send'}</button>
        {fromVoice && text.trim() && <button type="button" className="text-button" disabled={!!busy} onClick={() => useAsGoal(text)}><Target size={15} />Use as goal</button>}
      </div>
    </form>
    <ErrorNotice message={error} />
  </div>
}
