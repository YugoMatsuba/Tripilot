# Tripilot
Travel planning AI agent

## Frontend

The React frontend uses TypeScript and Vite. With Node.js and npm installed, run these commands from the repository root.

```sh
cd frontend
npm ci
npm run dev
```

Open the local URL printed by Vite. From `frontend/`, run `npm run lint` to check the code and `npm run build` to type-check and build the app into `dist/`.

### Chat integration

The chat starts empty. Messages stay in memory and reset on refresh. Without a client the app makes no chat requests and generates no replies.

Once the API is ready, pass a `client` prop to `App` in `frontend/src/main.tsx`. The frontend's `ChatClient` interface in `frontend/src/chat.ts` accepts a local trip ID and message text and returns the assistant’s text. The adapter can map local IDs to backend conversation IDs. History loading and structured itinerary rendering will depend on the API schema.
