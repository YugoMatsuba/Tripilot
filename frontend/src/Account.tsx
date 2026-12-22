import { useEffect, useState } from 'react'
import { Plane } from 'lucide-react'
import App from './App'
import { api, chatClient, loadTrips, type Trip } from './chat'

type Session = { email: string, trips: Trip[] }

export default function Account() {
  const [session, setSession] = useState<Session | null>(null)
  const [register, setRegister] = useState(false)
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState('')

  useEffect(() => {
    let active = true
    async function restore() {
      try {
        const response = await fetch('/api/auth/me')
        if (response.status === 401) return
        if (!response.ok) throw new Error()
        const { email } = await response.json()
        const trips = await loadTrips()
        if (active) setSession({ email, trips })
      } catch {
        if (active) setError('Unable to load your account. Check the connection and try again.')
      } finally {
        if (active) setBusy(false)
      }
    }
    void restore()
    return () => { active = false }
  }, [])

  if (session) return <App client={chatClient} initial={session.trips} email={session.email}
    logout={async () => {
      await api('/auth/logout', {})
      setSession(null)
      setRegister(false)
    }} />

  return <div className="account">
    <form onSubmit={async event => {
      event.preventDefault()
      const fields = new FormData(event.currentTarget)
      setBusy(true)
      setError('')
      try {
        const { email } = await api(register ? '/auth/register' : '/auth/login', Object.fromEntries(fields))
        setSession({ email, trips: await loadTrips() })
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Please try again.')
      } finally {
        setBusy(false)
      }
    }}>
      <div className="brand"><span className="logo"><Plane fill="currentColor" /></span><strong>Tripilot</strong></div>
      <h2>{register ? 'Create your account' : 'Sign in to plan your trips'}</h2>
      <label>Email<input name="email" type="email" autoComplete="email" required /></label>
      <label>Password<input name="password" type="password" minLength={12} maxLength={256}
        autoComplete={register ? 'new-password' : 'current-password'} required /></label>
      {register && <small>Use at least 12 characters.</small>}
      {error && <p role="alert">{error}</p>}
      <button className="new" disabled={busy}>{busy ? 'Please wait…' : register ? 'Create account' : 'Sign in'}</button>
      <button type="button" disabled={busy} onClick={() => { setRegister(!register); setError('') }}>
        {register ? 'Already registered? Sign in' : 'New here? Create an account'}
      </button>
    </form>
  </div>
}
