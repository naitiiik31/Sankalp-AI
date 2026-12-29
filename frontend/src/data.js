import { createClient } from '@supabase/supabase-js'

const url = import.meta.env.VITE_SUPABASE_URL
const key = import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY
export const auth = url && key ? createClient(url, key).auth : null
const apiUrl = (import.meta.env.VITE_API_URL || 'http://localhost:8000').replace(/\/$/, '')

export async function api(path, method = 'GET', data) {
  const { data: { session }, error } = await auth.getSession()
  if (error || !session) throw new Error('Sign in to continue.')
  let response
  try {
    response = await fetch(apiUrl + path, {
      method,
      headers: {
        Authorization: `Bearer ${session.access_token}`,
        ...(data ? { 'Content-Type': data instanceof Blob ? data.type : 'application/json' } : {}),
      },
      body: data instanceof Blob ? data : data ? JSON.stringify(data) : undefined,
    })
  } catch {
    throw new Error('The planner is unreachable. Check your connection and try again.')
  }
  if (response.status === 204) return null
  const result = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = result?.detail
    throw new Error(typeof detail === 'string' ? detail :
      detail?.[0]?.msg || 'The request could not be completed. Try again.')
  }
  return result
}

export const weekdays = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
export const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone

export function localDate(zone = timezone, offset = 0) {
  const parts = Object.fromEntries(new Intl.DateTimeFormat('en', {
    timeZone: zone, year: 'numeric', month: '2-digit', day: '2-digit',
  }).formatToParts().map(({ type, value }) => [type, value]))
  const date = new Date(`${parts.year}-${parts.month}-${parts.day}T00:00:00Z`)
  date.setUTCDate(date.getUTCDate() + offset)
  return date.toISOString().slice(0, 10)
}

export function displayDate(value, options = { month: 'short', day: 'numeric' }) {
  return new Intl.DateTimeFormat('en', { ...options, timeZone: 'UTC' })
    .format(new Date(`${value}T00:00:00Z`))
}

export const COACHING_LANGUAGES = [
  { value: 'Hinglish', label: 'Hinglish' },
  { value: 'Hindi', label: 'हिन्दी · Hindi' },
  { value: 'English', label: 'English' },
  { value: 'Gujarati', label: 'ગુજરાતી · Gujarati' },
  { value: 'Marathi', label: 'मराठी · Marathi' },
  { value: 'Bengali', label: 'বাংলা · Bengali' },
  { value: 'Tamil', label: 'தமிழ் · Tamil' },
  { value: 'Telugu', label: 'తెలుగు · Telugu' },
  { value: 'Kannada', label: 'ಕನ್ನಡ · Kannada' },
  { value: 'Malayalam', label: 'മലയാളം · Malayalam' },
  { value: 'Punjabi', label: 'ਪੰਜਾਬੀ · Punjabi' },
  { value: 'Odia', label: 'ଓଡ଼ିଆ · Odia' },
]
