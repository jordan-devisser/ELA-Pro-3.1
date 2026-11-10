import { useSyncExternalStore, type FocusEvent } from 'react'
import { createPortal } from 'react-dom'
import toastService, { type ToastVariant } from '../services/toastService'
import './ToastViewport.css'

const VARIANT_SYMBOLS: Record<ToastVariant, string> = {
  error: '!',
  success: '✓',
  warning: '!',
  info: 'i',
}

function resumeAfterFocusLeaves(event: FocusEvent<HTMLElement>, id: string) {
  if (!event.currentTarget.contains(event.relatedTarget as Node | null)) toastService.resume(id)
}

function ToastViewport() {
  const notifications = useSyncExternalStore(
    toastService.subscribe,
    toastService.getSnapshot,
    toastService.getSnapshot,
  )

  if (notifications.length === 0) return null

  return createPortal(
    <section className="app-toast-viewport" aria-label="Notifications">
      {notifications.map(notification => (
        <article
          aria-atomic="true"
          className={`app-toast app-toast--${notification.variant}`}
          key={notification.id}
          onBlur={event => resumeAfterFocusLeaves(event, notification.id)}
          onFocus={() => toastService.pause(notification.id)}
          onMouseEnter={() => toastService.pause(notification.id)}
          onMouseLeave={() => toastService.resume(notification.id)}
          role={notification.variant === 'error' || notification.variant === 'warning' ? 'alert' : 'status'}
        >
          <span className="app-toast__symbol" aria-hidden="true">
            {VARIANT_SYMBOLS[notification.variant]}
          </span>
          <div className="app-toast__content">
            <p className="app-toast__title">{notification.title}</p>
            <p className="app-toast__message">{notification.message}</p>
          </div>
          <button
            aria-label={`Dismiss ${notification.title} notification`}
            className="app-toast__dismiss"
            onClick={() => toastService.dismiss(notification.id)}
            type="button"
          >
            ×
          </button>
        </article>
      ))}
    </section>,
    document.body,
  )
}

export default ToastViewport
