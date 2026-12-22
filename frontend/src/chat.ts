export type Message = {
  role: 'user' | 'assistant'
  text: string
  time: string
}

export type Trip = {
  id: string
  title: string
  dates?: string
  messages: Message[]
}

// Implement this adapter once the backend API contract is defined.
export type ChatClient = {
  send: (tripId: string, text: string) => Promise<string>
}

export function createTrip(): Trip {
  return { id: crypto.randomUUID(), title: 'New Trip', messages: [] }
}

export function now() {
  return new Date().toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' })
}
