export type ToastVariant = 'error' | 'success' | 'warning' | 'info'

export interface ToastOptions {
  title?: string
  durationMs?: number
  dedupeKey?: string
}

export interface ToastInput extends ToastOptions {
  message: string
  variant?: ToastVariant
}

export interface ToastNotification {
  readonly id: string
  readonly message: string
  readonly title: string
  readonly variant: ToastVariant
  readonly durationMs: number
  readonly dedupeKey: string
  readonly createdAt: number
}

type ToastListener = () => void
type VariantOptions = Omit<ToastInput, 'message' | 'variant'>

const MAX_VISIBLE_TOASTS = 5
const DEFAULT_DURATION_MS: Record<ToastVariant, number> = {
  error: 8000,
  success: 5000,
  warning: 7000,
  info: 5000,
}
const DEFAULT_TITLES: Record<ToastVariant, string> = {
  error: 'Something went wrong',
  success: 'Success',
  warning: 'Please check',
  info: 'Notice',
}

const listeners = new Set<ToastListener>()
const timers = new Map<string, number>()
const deadlines = new Map<string, number>()
const remainingTimes = new Map<string, number>()

let notifications: readonly ToastNotification[] = []
let nextToastId = 1

function notifyListeners() {
  listeners.forEach(listener => listener())
}

function cancelTimer(id: string) {
  const timer = timers.get(id)
  if (timer !== undefined) window.clearTimeout(timer)
  timers.delete(id)
  deadlines.delete(id)
}

function removeToast(id: string, notify: boolean) {
  const nextNotifications = notifications.filter(notification => notification.id !== id)
  if (nextNotifications.length === notifications.length) return

  cancelTimer(id)
  remainingTimes.delete(id)
  notifications = nextNotifications
  if (notify) notifyListeners()
}

function scheduleDismissal(id: string, durationMs: number) {
  cancelTimer(id)
  remainingTimes.set(id, durationMs)

  if (durationMs === 0) return

  deadlines.set(id, Date.now() + durationMs)
  timers.set(id, window.setTimeout(() => removeToast(id, true), durationMs))
}

function normaliseMessage(message: string) {
  const trimmed = message.trim()
  return trimmed || 'An unexpected error occurred.'
}

function createId() {
  const id = `toast-${Date.now()}-${nextToastId}`
  nextToastId += 1
  return id
}

function show(input: ToastInput): string {
  const variant = input.variant ?? 'info'
  const message = normaliseMessage(input.message)
  const durationMs = Math.max(0, input.durationMs ?? DEFAULT_DURATION_MS[variant])
  const dedupeKey = input.dedupeKey ?? `${variant}:${message}`
  const existing = notifications.find(notification => notification.dedupeKey === dedupeKey)
  const notification: ToastNotification = {
    id: existing?.id ?? createId(),
    message,
    title: input.title?.trim() || DEFAULT_TITLES[variant],
    variant,
    durationMs,
    dedupeKey,
    createdAt: Date.now(),
  }

  if (existing) {
    notifications = [
      ...notifications.filter(current => current.id !== existing.id),
      notification,
    ]
  } else {
    notifications = [...notifications, notification]
  }

  while (notifications.length > MAX_VISIBLE_TOASTS) {
    removeToast(notifications[0].id, false)
  }

  notifyListeners()
  scheduleDismissal(notification.id, durationMs)
  return notification.id
}

function showVariant(
  variant: ToastVariant,
  message: string,
  options: VariantOptions = {},
) {
  return show({ ...options, message, variant })
}

/**
 * A provider-free notification service that can be imported from any frontend
 * module. ToastViewport is mounted once in main.tsx and renders this store over
 * every route.
 */
export const toastService = {
  show,
  error: (message: string, options?: VariantOptions) => showVariant('error', message, options),
  success: (message: string, options?: VariantOptions) => showVariant('success', message, options),
  warning: (message: string, options?: VariantOptions) => showVariant('warning', message, options),
  info: (message: string, options?: VariantOptions) => showVariant('info', message, options),
  dismiss: (id: string) => removeToast(id, true),
  clear: () => {
    notifications.forEach(notification => cancelTimer(notification.id))
    remainingTimes.clear()
    notifications = []
    notifyListeners()
  },
  pause: (id: string) => {
    const deadline = deadlines.get(id)
    if (deadline === undefined) return

    remainingTimes.set(id, Math.max(0, deadline - Date.now()))
    cancelTimer(id)
  },
  resume: (id: string) => {
    const notification = notifications.find(current => current.id === id)
    if (!notification || notification.durationMs === 0 || timers.has(id)) return

    const remainingMs = remainingTimes.get(id) ?? notification.durationMs
    if (remainingMs <= 0) {
      removeToast(id, true)
      return
    }
    scheduleDismissal(id, remainingMs)
  },
  subscribe: (listener: ToastListener) => {
    listeners.add(listener)
    return () => listeners.delete(listener)
  },
  getSnapshot: () => notifications,
} as const

export default toastService
