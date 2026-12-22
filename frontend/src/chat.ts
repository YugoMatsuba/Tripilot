import type { ComparisonData } from './Comparison'

export type Message = {
  role: 'user' | 'assistant'
  text: string
  time: string
  itinerary?: Day[]
  comparison?: ComparisonData
}

export type Trip = {
  id: string
  title: string
  dates?: string
  messages: Message[]
}

type Day = { date: string, activities: string[] }
type Reply = {
  status: 'needs_input' | 'complete'
  text: string
  comparison: ComparisonData | null
}

export type ChatClient = {
  deleteTrip: (tripId: string) => Promise<void>
  send: (tripId: string, text: string, show: (value: string) => void) => Promise<Reply>
}

export function createTrip(): Trip {
  return { id: crypto.randomUUID(), title: 'New Trip', messages: [] }
}

export function now() {
  return new Date().toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' })
}

export async function api(path: string, body?: object) {
  const response = await fetch('/api' + path, body ? {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  } : {})
  if (!response.ok) {
    if (response.status === 401 && !path.startsWith('/auth/')) window.location.reload()
    throw new Error(response.status === 429 ? 'Too many attempts. Wait a minute and try again.'
      : response.status === 422 ? 'Enter a valid email and at least 12 password characters.'
      : response.status === 401 ? 'Incorrect email or password.'
      : response.status === 409 ? 'This email is already registered.'
      : 'Could not reach Tripilot. Please try again.')
  }
  return response.json()
}

export async function loadTrips(): Promise<Trip[]> {
  const trips: Trip[] = await api('/trips')
  for (const trip of trips) {
    for (const message of trip.messages) {
      message.time = new Date(message.time).toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' })
    }
  }
  return trips.length ? trips : [createTrip()]
}

export const chatClient: ChatClient = {
  async deleteTrip(tripId) {
    const response = await fetch(`/api/trips/${encodeURIComponent(tripId)}`, { method: 'DELETE' })
    if (response.status === 401) window.location.reload()
    // A failed first message or deletion in another tab can leave only a local entry.
    if (response.status !== 204 && response.status !== 404) throw new Error('Deletion failed')
  },
  async send(tripId, text, show) {
    const response = await fetch(`/api/trips/${encodeURIComponent(tripId)}/messages`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/x-ndjson' },
      body: JSON.stringify({ text }),
    })
    if (response.status === 401) window.location.reload()
    if (!response.ok || !response.body) throw new Error('Chat unavailable')
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
    let buffer = ''
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += value
      const lines = buffer.split('\n')
      buffer = lines.pop()!
      for (const line of lines) {
        if (!line) continue
        const event = JSON.parse(line)
        if (event.error) throw new Error(event.error)
        if (event.result) return event.result as Reply
        show(event.preview ?? event.progress)
      }
    }
    throw new Error('Stream interrupted')
  },
}
