import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { ClerkProvider } from '@clerk/react'
import './index.css'
import App from './App.jsx'
import { getDevAuthUserId } from './devAuth'

const publishableKey = import.meta.env.VITE_CLERK_PUBLISHABLE_KEY
// Dev server only (see devAuth.js): a production build always mounts Clerk.
const devAuthUserId = import.meta.env.DEV && getDevAuthUserId()

if (devAuthUserId) {
  console.warn(`CaughtOnDash: dev sign-in stub active as "${devAuthUserId}" (Vite dev server only)`)
}

createRoot(document.getElementById('root')).render(
  <StrictMode>
    {devAuthUserId ? (
      <App />
    ) : (
      <ClerkProvider publishableKey={publishableKey}>
        <App />
      </ClerkProvider>
    )}
  </StrictMode>,
)
