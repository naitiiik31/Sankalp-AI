import { createContext, useContext, useEffect, useState } from 'react'
import { Monitor, Moon, Sun } from 'lucide-react'

const STORAGE_KEY = 'sankalp-theme'
const ThemeContext = createContext({ preference: 'system', resolved: 'light', setPreference: () => {} })

function resolveTheme(preference) {
  if (preference === 'dark' || preference === 'light') return preference
  if (typeof window !== 'undefined' && window.matchMedia?.('(prefers-color-scheme: dark)').matches) return 'dark'
  return 'light'
}

function applyTheme(preference) {
  const resolved = resolveTheme(preference)
  const root = document.documentElement
  root.dataset.theme = resolved
  root.style.colorScheme = resolved
  const meta = document.querySelector('meta[name="theme-color"]')
  if (meta) meta.setAttribute('content', resolved === 'dark' ? '#0b0e17' : '#f6f7fb')
  return resolved
}

export function ThemeProvider({ children }) {
  const [preference, setPreferenceState] = useState(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY)
      return saved === 'light' || saved === 'dark' || saved === 'system' ? saved : 'system'
    } catch {
      return 'system'
    }
  })
  const [resolved, setResolved] = useState(() => resolveTheme(preference))

  useEffect(() => {
    setResolved(applyTheme(preference))
    try { localStorage.setItem(STORAGE_KEY, preference) } catch {}
    if (preference !== 'system' || !window.matchMedia) return
    const mq = window.matchMedia('(prefers-color-scheme: dark)')
    const onChange = () => setResolved(applyTheme('system'))
    mq.addEventListener?.('change', onChange)
    return () => mq.removeEventListener?.('change', onChange)
  }, [preference])

  return (
    <ThemeContext.Provider value={{ preference, resolved, setPreference: setPreferenceState }}>
      {children}
    </ThemeContext.Provider>
  )
}

export function useTheme() {
  return useContext(ThemeContext)
}

const OPTIONS = [
  { value: 'light', label: 'Light theme', icon: Sun },
  { value: 'system', label: 'System theme', icon: Monitor },
  { value: 'dark', label: 'Dark theme', icon: Moon },
]

export function ThemeToggle({ compact = false }) {
  const { preference, setPreference } = useTheme()
  return (
    <div className={`theme-toggle ${compact ? 'compact' : ''}`} role="radiogroup" aria-label="Appearance theme">
      {OPTIONS.map(({ value, label, icon: Icon }) => {
        const active = preference === value
        return (
          <button
            key={value}
            type="button"
            role="radio"
            aria-checked={active}
            aria-label={label}
            title={label}
            className={active ? 'active' : ''}
            onClick={() => setPreference(value)}
          >
            <Icon size={compact ? 14 : 15} strokeWidth={2} />
            {!compact && <span>{value[0].toUpperCase() + value.slice(1)}</span>}
          </button>
        )
      })}
    </div>
  )
}
