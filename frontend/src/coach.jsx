import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Mic, Send, Square, Target, Volume2 } from 'lucide-react'
import { api } from './data'
import { ErrorNotice } from './forms'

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

export function Coach({ profile }) {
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
  const held = useRef(false)
  const timer = useRef(null)
  const player = useRef(null)
  const end = useRef(null)

  useEffect(() => { sessionStorage.setItem(STORE, JSON.stringify(messages.slice(-20))) }, [messages])
  useEffect(() => { end.current?.scrollIntoView?.({ block: 'nearest' }) }, [messages, busy])
  useEffect(() => () => { clearInterval(timer.current); recorder.current?.stream?.getTracks().forEach(t => t.stop()) }, [])

  async function startRecording() {
    held.current = true
    if (busy) return
    setError('')
    const type = recorderType()
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia || !type) {
      setError('Voice recording needs a current browser on HTTPS or localhost. You can type instead.')
      return
    }
    let stream
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }) } catch (failure) {
      setError(micError(failure))
      return
    }
    const chunks = []
    const media = new MediaRecorder(stream, { mimeType: type })
    const started = Date.now()
    media.ondataavailable = event => event.data.size && chunks.push(event.data)
    media.onstop = () => {
      stream.getTracks().forEach(track => track.stop())
      clearInterval(timer.current)
      setSeconds(0)
      void upload(new Blob(chunks, { type: type.split(';')[0] }), (Date.now() - started) / 1000)
    }
    recorder.current = media
    setBusy('recording')
    media.start()
    if (!held.current) { media.stop(); return }
    setSeconds(0)
    timer.current = setInterval(() => {
      const elapsed = Math.floor((Date.now() - started) / 1000)
      setSeconds(elapsed)
      if (elapsed >= MAX_SECONDS) stopRecording()
    }, 250)
  }

  function stopRecording() {
    held.current = false
    if (recorder.current?.state === 'recording') recorder.current.stop()
  }

  async function upload(blob, duration) {
    if (duration < 0.7 || blob.size < 1000) { setBusy(''); setError('The recording was too short. Hold the button while you speak.'); return }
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
      const { reply } = await api('/coach/chat', 'POST', { language, messages: recent })
      setMessages([...next, { role: 'assistant', content: reply, language }])
    } catch (failure) {
      setError(`${failure.message} Your goals and planner still work.`)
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
  const holdKeys = event => event.key === ' ' || event.key === 'Enter'
  return <div className="page-stack coach">
    <div className="section-title">
      <div className="stack coach-head"><h1>Voice coach</h1><p className="muted">Type, or hold the mic to speak for up to {MAX_SECONDS} seconds. Audio plays only when you press Play.</p></div>
      <label className="coach-language">Language<select value={language} disabled={!!busy} onChange={event => setLanguage(event.target.value)}>
        {LANGUAGES.map(name => <option key={name}>{name}</option>)}
      </select></label>
    </div>
    <section className="panel chat-log" aria-label="Conversation" aria-live="polite">
      {!messages.length && <p className="muted">Tell the coach what you keep putting off, or describe a goal you want to plan.</p>}
      {messages.map((message, index) => <div className={`bubble ${message.role}`} key={index}>
        <p>{message.content}</p>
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
        <button type="button" className={`button ${recording ? 'danger' : 'secondary'} mic`} aria-pressed={recording}
          disabled={!!busy && !recording}
          onPointerDown={event => { event.preventDefault(); void startRecording() }} onPointerUp={stopRecording} onPointerLeave={stopRecording}
          onKeyDown={event => { if (holdKeys(event) && !event.repeat) { event.preventDefault(); void startRecording() } }}
          onKeyUp={event => { if (holdKeys(event)) stopRecording() }} onContextMenu={event => event.preventDefault()}>
          {recording ? <><Square size={16} />Release to stop · {MAX_SECONDS - seconds}s</> : <><Mic size={17} />{busy === 'transcribing' ? 'Transcribing…' : 'Hold to talk'}</>}
        </button>
        <button className="button primary" disabled={!!busy || !text.trim()}><Send size={16} />Send</button>
        {fromVoice && text.trim() && <button type="button" className="text-button" disabled={!!busy} onClick={() => useAsGoal(text)}><Target size={15} />Use as goal</button>}
      </div>
    </form>
    <ErrorNotice message={error} />
  </div>
}
