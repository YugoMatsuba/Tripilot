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
        <textarea ref={input} rows={1} value={text} aria-label="Message" placeholder="Ask Tripilot anything about your trip..."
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

export default function App({ client }: { client?: ChatClient }) {
  const [trips, setTrips] = useState(() => [createTrip()])
  const [active, setActive] = useState(trips[0].id)
  const [waiting, setWaiting] = useState<string[]>([])
  const [errors, setErrors] = useState<Record<string, boolean>>({})
  const [menu, setMenu] = useState(false)
  const [profile, setProfile] = useState(false)
  const log = useRef<HTMLDivElement>(null)
  const trip = trips.find(item => item.id === active)!
  const pending = waiting.includes(active)

  useLayoutEffect(() => {
    const view = log.current!
    view.scrollTop = view.scrollHeight
  }, [trip.messages])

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
    if (!client) return
    setErrors(previous => ({ ...previous, [active]: false }))
    setWaiting(ids => [...ids, active])
    try {
      const text = await client.send(active, message.text)
      const reply: Message = { role: 'assistant', text, time: now() }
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
          {profile && <div className="popover"><b>Guest</b><br />Chats reset on refresh.</div>}
        </header>
        <div className="log" role="log" aria-label="Trip conversation" ref={log} onClick={() => setProfile(false)}>
          {!trip.messages.length && <div className="welcome"><Logo /><h2>Where would you like to go?</h2>Share your destination, dates and budget to get started.</div>}
          {trip.messages.map((message, index) => (
            <article key={index} className={message.role} aria-label={message.role === 'user' ? 'You' : 'Tripilot'}>
              {message.role === 'assistant' && <Logo />}
              <div className="bubble">
                <p>{message.text}</p>
                {message.role === 'assistant' && <time>{message.time}</time>}
              </div>
              {message.role === 'user' && <time>{message.time}</time>}
            </article>
          ))}
          {pending && <article className="assistant"><Logo /><div className="bubble">Thinking…</div></article>}
        </div>
        {!client && <p className="status" role="status">Backend not connected · Messages stay in this tab until you refresh.</p>}
        {errors[active] && <p className="status" role="alert">Couldn’t get a reply. Please send your message again.</p>}
        <Composer key={active} send={send} pending={pending} />
      </main>
    </div>
  )
}
