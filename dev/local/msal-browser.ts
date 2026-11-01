export type LocalRole = 'student' | 'teacher' | 'admin'

export interface AccountInfo {
  homeAccountId: string
  localAccountId: string
  environment: string
  tenantId: string
  username: string
  name: string
  idTokenClaims?: Record<string, unknown>
}

export const InteractionStatus = {
  Startup: 'startup',
  Login: 'login',
  Logout: 'logout',
  AcquireToken: 'acquireToken',
  SsoSilent: 'ssoSilent',
  HandleRedirect: 'handleRedirect',
  None: 'none',
} as const

export class InteractionRequiredAuthError extends Error {
  constructor(message = 'A local development account must be selected.') {
    super(message)
    this.name = 'InteractionRequiredAuthError'
  }
}

const STORAGE_KEY = 'elapro.local-role'

const accountDetails: Record<
  LocalRole,
  { email: string; name: string; token: string }
> = {
  student: {
    email: 'student01@example.com',
    name: 'Joaquim Aragão',
    token: 'local-student',
  },
  teacher: {
    email: 'teacher01@example.com',
    name: 'Evan Miller',
    token: 'local-teacher',
  },
  admin: {
    email: 'admin@example.com',
    name: 'Erika Williams',
    token: 'local-admin',
  },
}

function asRole(value: unknown): LocalRole | null {
  if (value === 'student' || value === 'teacher' || value === 'admin') {
    return value
  }

  return null
}

function accountFor(role: LocalRole): AccountInfo {
  const selected = accountDetails[role]

  return {
    homeAccountId: `local.${role}`,
    localAccountId: `local.${role}`,
    environment: 'local-development',
    tenantId: 'local-development',
    username: selected.email,
    name: selected.name,
    idTokenClaims: {
      sub: `local.${role}`,
      email: selected.email,
      name: selected.name,
    },
  }
}

function initialRole(): LocalRole | null {
  const url = new URL(window.location.href)
  const requestedRole = asRole(url.searchParams.get('as'))

  if (requestedRole) {
    sessionStorage.setItem(STORAGE_KEY, requestedRole)

    // Remove the selector so refreshes show an ordinary application URL.
    url.searchParams.delete('as')
    window.history.replaceState(
      null,
      '',
      `${url.pathname}${url.search}${url.hash}`,
    )

    return requestedRole
  }

  return asRole(sessionStorage.getItem(STORAGE_KEY))
}

export class PublicClientApplication {
  private role: LocalRole | null

  constructor(_configuration: unknown) {
    this.role = initialRole()
  }

  getAllAccounts(): AccountInfo[] {
    return this.role ? [accountFor(this.role)] : []
  }

  getActiveAccount(): AccountInfo | null {
    return this.role ? accountFor(this.role) : null
  }

  setActiveAccount(account: AccountInfo | null): void {
    if (!account) {
      this.role = null
      sessionStorage.removeItem(STORAGE_KEY)
      return
    }

    const role = (
      Object.keys(accountDetails) as LocalRole[]
    ).find(candidate => accountDetails[candidate].email === account.username)

    if (!role) {
      throw new Error(`Unknown local account: ${account.username}`)
    }

    this.role = role
    sessionStorage.setItem(STORAGE_KEY, role)
  }

  async acquireTokenSilent(_request: unknown): Promise<{
    accessToken: string
    account: AccountInfo
    expiresOn: Date
    scopes: string[]
    tokenType: string
  }> {
    if (!this.role) {
      throw new InteractionRequiredAuthError()
    }

    return {
      accessToken: accountDetails[this.role].token,
      account: accountFor(this.role),
      expiresOn: new Date(Date.now() + 60 * 60 * 1000),
      scopes: ['local.access'],
      tokenType: 'Bearer',
    }
  }

  async loginRedirect(_request?: unknown): Promise<void> {
    const answer = window.prompt(
      'Local development account: enter student, teacher, or admin',
      'student',
    )

    if (answer === null) return

    const role = asRole(answer.trim().toLowerCase())

    if (!role) {
      window.alert('Choose exactly one of: student, teacher, admin.')
      return
    }

    sessionStorage.setItem(STORAGE_KEY, role)
    window.location.assign('/auth/callback')
  }

  async acquireTokenRedirect(request?: unknown): Promise<void> {
    await this.loginRedirect(request)
  }

  async logoutRedirect(options?: {
    postLogoutRedirectUri?: string
  }): Promise<void> {
    this.role = null
    sessionStorage.removeItem(STORAGE_KEY)
    window.location.assign(options?.postLogoutRedirectUri ?? '/')
  }
}