import { PublicClientApplication } from '@azure/msal-browser'

const clientId = import.meta.env.VITE_MSAL_CLIENT_ID ?? ''
const authority =
  import.meta.env.VITE_MSAL_AUTHORITY ?? 'https://login.microsoftonline.com/common'

export const loginRequest = {
  scopes: ['User.Read'],
}

if (!clientId) {
  console.warn(
    'MSAL is not configured yet. Add VITE_MSAL_CLIENT_ID and VITE_MSAL_AUTHORITY to apps/web/.env before signing in.',
  )
}

export const msalConfig = {
  auth: {
    clientId,
    authority,
    redirectUri: window.location.origin,
    postLogoutRedirectUri: window.location.origin,
  },
  cache: {
    cacheLocation: 'sessionStorage',
    storeAuthStateInCookie: false,
  },
}

export const msalInstance = new PublicClientApplication(msalConfig)
