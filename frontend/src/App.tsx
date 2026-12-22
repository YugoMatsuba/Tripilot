import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import Comparison from './Comparison'
import { Menu, Plane, Plus, Send, Trash2, UserRound } from 'lucide-react'
import { createTrip, now, type ChatClient, type Message, type Trip } from './chat'

function Logo() {
  return <span className="logo"><Plane fill="currentColor" /></span>
}

function UpdateNotice({ busy }: { busy: boolean }) {
  const [available, setAvailable] = useState(false)
  useEffect(() => {
    if (!import.meta.env.PROD || available) return
    const running = document.querySelector<HTMLScriptElement>('script[type="module"][src]')?.src
    async function check() {
      try {
        const response = await fetch('/', { cache: 'no-store' })
        if (!response.ok) return
        const html = new DOMParser().parseFromString(await response.text(), 'text/html')
        const next = html.querySelector('script[type="module"][src]')?.getAttribute('src')
        if (running && next && new URL(next, location.href).href !== running) setAvailable(true)
      } catch {
        // An offline tab can check again when it regains focus.
      }
    }
    window.addEventListener('focus', check)
    return () => window.removeEventListener('focus', check)
  }, [available])
  return available && !busy ? <button className="reload-app" onClick={() => location.reload()}>
    Tripilot has updated. Reload to see the latest results view.
  </button> : null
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
        <textarea ref={input} maxLength={4000} rows={1} value={text} aria-label="Message" placeholder="Where from, where to, dates and budget…"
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
  const dialog = useRef<HTMLDialogElement>(null)
  const [target, setTarget] = useState<Trip | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState(false)
  const log = useRef<HTMLDivElement>(null)
  const trip = trips.find(item => item.id === active)!
  const preview = progress[active]
  const pending = waiting.includes(active)

  useLayoutEffect(() => {
    const view = log.current!
    if (trip.messages.at(-1)?.comparison && !pending) {
      view.lastElementChild?.scrollIntoView({ block: 'start' })
    } else view.scrollTop = view.scrollHeight
  }, [trip.messages, preview, pending])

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

  async function deleteTrip() {
    if (!target || deleting) return
    setDeleting(true)
    setDeleteError(false)
    try {
      await client.deleteTrip(target.id)
      const fallback = trips.find(item => item.id !== target.id) ?? createTrip()
      setTrips(current => current.length === 1 ? [fallback] : current.filter(item => item.id !== target.id))
      if (target.id === active) select(fallback.id)
      dialog.current?.close()
    } catch {
      setDeleteError(true)
    } finally {
      setDeleting(false)
    }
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
      const { text, status, comparison } = await client.send(active, message.text,
        value => setProgress(previous => ({ ...previous, [active]: value })))
      const reply: Message = {
        role: 'assistant', text, time: now(),
        comparison: status === 'complete' && comparison ? comparison : undefined,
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
      if (event.key === 'Escape' && !dialog.current?.open) select(active)
    }}>
      {menu && <button className="shade" aria-label="Close trips" onClick={() => setMenu(false)} />}
      <aside className={menu ? 'open' : ''}>
        <div className="brand"><Logo /><div><strong>Tripilot</strong>Flights &amp; stays on a budget</div></div>
        <button className="new" onClick={newTrip}><Plus /> New Trip</button>
        <h2>Trips</h2>
        <nav aria-label="Trips">
          {!trips.some(item => item.messages.length) && <p>No trips yet</p>}
          {trips.filter(item => item.messages.length).map(item => (
            <div className="trip-row" key={item.id}>
              <button aria-current={item === trip} onClick={() => select(item.id)}>
                <span className="tile"><Plane /></span>
                <span><b>{item.title}</b>{item.dates}</span>
              </button>
              <button className="remove-trip" aria-label={`Delete trip: ${item.title}`}
                title={waiting.includes(item.id) ? 'Wait for the reply before deleting' : 'Delete trip'}
                disabled={waiting.includes(item.id)} onClick={() => {
                  setTarget(item)
                  setDeleteError(false)
                  dialog.current?.showModal()
                }}><Trash2 /></button>
            </div>
          ))}
        </nav>
      </aside>
      <dialog className="delete-trip" ref={dialog} aria-labelledby="delete-title"
        aria-describedby="delete-description" onClose={() => setTarget(null)}
        onCancel={event => { if (deleting) event.preventDefault() }}>
        <h2 id="delete-title">Delete trip?</h2>
        <p id="delete-description">This permanently deletes “{target?.title}” and all its messages and saved results.</p>
        {deleteError && <p role="alert">Couldn’t delete this trip. Please try again.</p>}
        <div>
          <button disabled={deleting} onClick={() => dialog.current?.close()}>Cancel</button>
          <button disabled={deleting} className="confirm-delete" onClick={deleteTrip}>
            {deleting ? 'Deleting…' : 'Delete trip'}
          </button>
        </div>
      </dialog>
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
          {!trip.messages.length && <div className="welcome"><Logo /><h2>Where are you flying?</h2>Search for flights, accommodation, or both.
            <p>Try “Find round-trip flights from Tokyo to Paris for two adults, departing 4 July and returning 11 July 2027. We’ll share one hotel room. Our budget is ¥500,000 per person for flights and accommodation combined. Prioritize shorter flights and highly rated hotels.”</p></div>}
          {trip.messages.map((message, index) => (
            <article key={trip.id + index} className={message.comparison ? 'assistant has-options' : message.role} aria-label={message.role === 'user' ? 'You' : 'Tripilot'}>
              {message.role === 'assistant' && <Logo />}
              <div className="bubble">
                <p>{message.text}</p>
                {message.comparison && <Comparison data={message.comparison} />}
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
        <UpdateNotice busy={waiting.length > 0} />
        <Composer key={active} send={send} pending={pending} />
      </main>
    </div>
  )
}
