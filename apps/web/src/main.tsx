import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { MsalProvider } from '@azure/msal-react'
import './index.css'
import App from './App.tsx'
import { msalInstance } from './auth/msalConfig.ts'
import ToastViewport from './components/ToastViewport.tsx'
import { installHttpErrorToastObserver } from './services/httpErrorToastObserver.ts'

installHttpErrorToastObserver()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <>
      <MsalProvider instance={msalInstance}>
        <App />
      </MsalProvider>
      <ToastViewport />
    </>
  </StrictMode>,
)
