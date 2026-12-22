import { useLayoutEffect, useRef, useState } from 'react'
import { Menu, Plane, Plus, Send, UserRound } from 'lucide-react'
import { createTrip, now, type ChatClient, type Message, type Trip } from './chat'

function Logo() {
  return <span className="logo"><Plane fill="currentColor" /></span>
}

function Composer({ send, pending }: { send: (message: Message) => void, pending: boolean }) {
  const [text, setText] = useState('')
  const input = useRef<HTMLTextAreaElement>(null)
  const disabled = pending || !text.trim()

  return (
    <footer>
      <form onSubmit={event => {
        event.preventDefault()
        if (disabled) return
        send({ role: 'user', text: text.trim(), time: now() })
        setText('')
        input.current?.focus()
      }}>
        <textarea ref={input} maxLength={4000} rows={1} value={text} aria-label="Message" placeholder="Ask Tripilot anything about your trip..."
          onChange={event => setText(event.target.value)}
          onKeyDown={event => {
            if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault()
              event.currentTarget.form?.requestSubmit()
            }
          }} />
        <button className="send" disabled={disabled} aria-label="Send message"><Send /></button>
      </form>
    </footer>
  )
}

export default function App({ client, initial, email, logout }: {
  client: ChatClient, initial: Trip[], email: string, logout: () => Promise<void>
}) {
  const [trips, setTrips] = useState(initial)
  const [active, setActive] = useState(trips[0].id)
  const [logoutError, setLogoutError] = useState(false)
  const [progress, setProgress] = useState<Record<string, string>>({})
  const [waiting, setWaiting] = useState<string[]>([])
  const [errors, setErrors] = useState<Record<string, boolean>>({})
  const [menu, setMenu] = useState(false)
  const [profile, setProfile] = useState(false)
  const log = useRef<HTMLDivElement>(null)
  const trip = trips.find(item => item.id === active)!
  const preview = progress[active]
  const pending = waiting.includes(active)

  useLayoutEffect(() => {
    const view = log.current!
    view.scrollTop = view.scrollHeight
  }, [trip.messages, preview])

  function select(id: string) {
    setActive(id)
    setMenu(false)
    setProfile(false)
  }

  function newTrip() {
    const blank = trips.find(item => !item.messages.length)
    if (blank) return select(blank.id)
    const next = createTrip()
    setTrips([next, ...trips])
    select(next.id)
  }

  async function send(message: Message) {
    function update(change: (current: Trip) => Trip) {
      setTrips(items => items.map(item => item.id === active ? change(item) : item))
    }
    const history = [...trip.messages, message]
    update(current => ({
      ...current, messages: history,
      title: current.messages.length ? current.title : message.text,
    }))
    setProgress(previous => ({ ...previous, [active]: "Connecting…" }))
    setErrors(previous => ({ ...previous, [active]: false }))
    setWaiting(ids => [...ids, active])
    try {
      const { text, status, itinerary } = await client.send(active, message.text,
        value => setProgress(previous => ({ ...previous, [active]: value })))
      const reply: Message = {
        role: 'assistant', text, time: now(),
        itinerary: status === 'complete' && itinerary ? itinerary : undefined,
      }
      update(current => ({ ...current, messages: [...history, reply] }))
    } catch {
      setErrors(previous => ({ ...previous, [active]: true }))
    } finally {
      setWaiting(ids => ids.filter(id => id !== active))
    }
  }

  return (
    <div className="app" onKeyDown={event => {
      if (event.key === 'Escape') select(active)
    }}>
      {menu && <button className="shade" aria-label="Close trips" onClick={() => setMenu(false)} />}
      <aside className={menu ? 'open' : ''}>
        <div className="brand"><Logo /><div><strong>Tripilot</strong>Your AI Travel Planner</div></div>
        <button className="new" onClick={newTrip}><Plus /> New Trip</button>
        <h2>Trips</h2>
        <nav aria-label="Trips">
          {!trips.some(item => item.messages.length) && <p>No trips yet</p>}
          {trips.filter(item => item.messages.length).map(item => (
            <button key={item.id} aria-current={item === trip} onClick={() => select(item.id)}>
              <span className="tile"><Plane /></span>
              <span><b>{item.title}</b>{item.dates}</span>
            </button>
          ))}
        </nav>
      </aside>
      <main>
        <header>
          <button className="menu" aria-label="Show trips" onClick={() => setMenu(true)}><Menu /></button>
          <b>{trip.title}</b>
          <button className="profile" aria-label="Profile" aria-expanded={profile} onClick={() => setProfile(!profile)}><UserRound /></button>
          {profile && <div className="popover"><b>{email}</b>
            <button onClick={() => logout().catch(() => setLogoutError(true))}>Sign out</button>
            {logoutError && <span role="alert">Sign out failed. Try again.</span>}</div>}
        </header>
        <div className="log" role="log" aria-label="Trip conversation" ref={log} onClick={() => setProfile(false)}>
          {!trip.messages.length && <div className="welcome"><Logo /><h2>Where would you like to go?</h2>Share your destination, dates and budget to get started.</div>}
          {trip.messages.map((message, index) => (
            <article key={index} className={message.role} aria-label={message.role === 'user' ? 'You' : 'Tripilot'}>
              {message.role === 'assistant' && <Logo />}
              <div className="bubble">
                <p>{message.text}</p>
                {message.itinerary && message.itinerary.length > 0 && (
                  <details>
                    <summary>Day-by-day itinerary</summary>
                    {message.itinerary.map((day, i) => (
                      <section key={i}>
                        <strong>{day.date}</strong>
                        <ul>{day.activities.map((item, j) => <li key={j}>{item}</li>)}</ul>
                      </section>
                    ))}
                  </details>
                )}
                {message.role === 'assistant' && <time>{message.time}</time>}
              </div>
              {message.role === 'user' && <time>{message.time}</time>}
            </article>
          ))}
          {pending && <article className="assistant"><Logo /><div className="bubble"><p>{preview}</p></div></article>}
        </div>
        {errors[active] && <p className="status" role="alert">Couldn’t get a reply. Please send your message again.</p>}
        <Composer key={active} send={send} pending={pending} />
      </main>
    </div>
  )
}
