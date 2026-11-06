import toastService from './toastService'

interface ApiErrorBody {
  detail?: unknown
}

interface RequestDetails {
  method: string
  url: URL
}

const API_BASE_URL = new URL(
  import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000',
  window.location.origin,
)

// Some API responses describe an expected empty state rather than an error the
// user needs to act on. Keep those exceptions here so page modules remain
// unaware of the toast system.
const QUIET_RESPONSES = [
  {
    method: 'GET',
    pathSuffix: '/api/v1/student/me/submissions/current',
    status: 404,
  },
] as const

let uninstallObserver: (() => void) | null = null

function requestDetails(input: RequestInfo | URL, init?: RequestInit): RequestDetails {
  const request = input instanceof Request ? input : null
  const rawUrl = request?.url ?? input.toString()

  return {
    method: (init?.method ?? request?.method ?? 'GET').toUpperCase(),
    url: new URL(rawUrl, window.location.origin),
  }
}

function isBackendRequest(url: URL) {
  if (url.origin !== API_BASE_URL.origin) return false

  const basePath = API_BASE_URL.pathname.replace(/\/$/, '')
  return url.pathname.startsWith(`${basePath}/api/`)
}

function isQuietResponse(request: RequestDetails, response: Response) {
  return QUIET_RESPONSES.some(rule => (
    rule.method === request.method
    && request.url.pathname.endsWith(rule.pathSuffix)
    && rule.status === response.status
  ))
}

function fallbackMessage(status: number) {
  if (status === 401) return 'Your session could not be verified. Please sign in again.'
  if (status === 403) return 'You do not have permission to perform this action.'
  if (status === 404) return 'The requested item could not be found.'
  if (status === 409) return 'The request conflicts with the latest saved information. Please refresh and try again.'
  if (status === 422) return 'Some submitted information is invalid. Please review it and try again.'
  if (status === 429) return 'Too many requests were made. Please wait a moment and try again.'
  if (status >= 500) return 'The service is temporarily unavailable. Please try again later.'
  return 'The request could not be completed. Please try again.'
}

function detailMessage(body: ApiErrorBody | null, status: number) {
  const detail = body?.detail
  if (typeof detail === 'string' && detail.trim()) return detail.trim()

  if (
    detail !== null
    && typeof detail === 'object'
    && !Array.isArray(detail)
    && 'message' in detail
    && typeof detail.message === 'string'
    && detail.message.trim()
  ) {
    return detail.message.trim()
  }

  // FastAPI validation errors are arrays containing field-level diagnostics.
  // Do not surface their input values or internal schema paths in a global toast.
  return fallbackMessage(status)
}

async function readErrorMessage(response: Response) {
  const contentType = response.headers.get('content-type') ?? ''
  if (!contentType.includes('application/json')) return fallbackMessage(response.status)

  const body = await response.json().catch(() => null) as ApiErrorBody | null
  return detailMessage(body, response.status)
}

async function showResponseError(request: RequestDetails, response: Response) {
  const message = await readErrorMessage(response)
  toastService.error(message, {
    title: 'Request failed',
    dedupeKey: `http:${request.method}:${request.url.pathname}:${response.status}:${message}`,
  })
}

/**
 * Observes the application's global fetch traffic and publishes a toast for
 * failed backend responses. The original Response is returned untouched; a
 * clone is used when reading the error payload.
 */
export function installHttpErrorToastObserver() {
  if (uninstallObserver) return uninstallObserver

  const originalFetch = window.fetch
  const observedFetch: typeof window.fetch = async (input, init) => {
    const request = requestDetails(input, init)
    const observe = isBackendRequest(request.url)

    try {
      const response = await originalFetch.call(window, input, init)
      if (observe && !response.ok && !isQuietResponse(request, response)) {
        void showResponseError(request, response.clone())
      }
      return response
    } catch (error) {
      if (observe && !(error instanceof DOMException && error.name === 'AbortError')) {
        toastService.error('Unable to reach the service. Check your connection and try again.', {
          title: 'Connection problem',
          dedupeKey: `network:${request.method}:${request.url.pathname}`,
        })
      }
      throw error
    }
  }

  window.fetch = observedFetch
  uninstallObserver = () => {
    if (window.fetch === observedFetch) window.fetch = originalFetch
    uninstallObserver = null
  }
  return uninstallObserver
}

export default installHttpErrorToastObserver

if (import.meta.hot) {
  import.meta.hot.dispose(() => uninstallObserver?.())
}
