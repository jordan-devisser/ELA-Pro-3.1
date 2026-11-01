import {
  createContext,
  useContext,
  useMemo,
  type ReactNode,
} from 'react'

import {
  InteractionStatus,
  PublicClientApplication,
  type AccountInfo,
} from './msal-browser'

interface MsalContextValue {
  instance: PublicClientApplication
  accounts: AccountInfo[]
  inProgress: string
}

const MsalContext = createContext<MsalContextValue | null>(null)

export function MsalProvider({
  instance,
  children,
}: {
  instance: PublicClientApplication
  children: ReactNode
}) {
  const value = useMemo<MsalContextValue>(
    () => ({
      instance,
      accounts: instance.getAllAccounts(),
      inProgress: InteractionStatus.None,
    }),
    [instance],
  )

  return (
    <MsalContext.Provider value={value}>
      {children}
    </MsalContext.Provider>
  )
}

export function useMsal(): MsalContextValue {
  const value = useContext(MsalContext)

  if (!value) {
    throw new Error('useMsal must be called inside MsalProvider.')
  }

  return value
}