import {
  InteractionRequiredAuthError,
  InteractionStatus,
  type AccountInfo,
  type IPublicClientApplication,
} from '@azure/msal-browser'
import { useMsal } from '@azure/msal-react'
import { useCallback, useEffect, useState } from 'react'
import { tokenRequest } from '../auth/msalConfig'

interface SubscriptionProps {
  firstName: string
}

interface StudentSubscription {
  id: number
  plan_id: number
  plan_name: string
  started_at: string
  expires_at: string | null
  ended_at: string | null
  cancelled_at: string | null
  status_name: 'Active' | 'Cancelled' | 'Expired'
}

interface StudentSubscriptionPlan {
  id: number
  name: string
  price: number
  currency: string
  billing_interval: string
  interval_count: number
  submissions_per_period: number | null
  is_active: boolean
}

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000'
const SUBSCRIPTIONS_PATH = '/api/v1/student/me/subscriptions'
const studentSubscriptionPaths = {
  current: `${SUBSCRIPTIONS_PATH}/current`,
  history: SUBSCRIPTIONS_PATH,
  plans: '/api/v1/student/subscription-plans',
  changePlan: `${SUBSCRIPTIONS_PATH}/change-plan`,
  cancel: (subscriptionId: number) => `${SUBSCRIPTIONS_PATH}/${subscriptionId}/cancel`,
}

async function requestStudentSubscriptionApi<T>(
  instance: IPublicClientApplication,
  accounts: AccountInfo[],
  path: string,
  init?: RequestInit,
): Promise<T> {
  const account = instance.getActiveAccount() ?? accounts[0]
  if (!account) {
    throw new Error('Your signed-in account could not be found. Please sign in again.')
  }

  let accessToken: string
  try {
    const token = await instance.acquireTokenSilent({ ...tokenRequest, account })
    accessToken = token.accessToken
  } catch (tokenError) {
    if (tokenError instanceof InteractionRequiredAuthError) {
      void instance.acquireTokenRedirect({ ...tokenRequest, account })
    }
    throw new Error('Unable to get an access token for subscriptions. Please sign in again.', {
      cause: tokenError,
    })
  }

  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers: {
      Accept: 'application/json',
      ...(init?.body ? { 'Content-Type': 'application/json' } : {}),
      ...init?.headers,
      Authorization: `Bearer ${accessToken}`,
    },
  })

  if (!response.ok) {
    const body = await response.json().catch(() => null) as {
      detail?: string | { message?: string }
    } | null
    if (typeof body?.detail === 'string') throw new Error(body.detail)
    if (typeof body?.detail?.message === 'string') throw new Error(body.detail.message)
    throw new Error(`The request failed (${response.status}). Please try again.`)
  }

  if (response.status === 204) return undefined as T
  return await response.json() as T
}

interface UseStudentSubscriptionsOptions {
  includeHistory?: boolean
}

// The dashboard shares this hook while its API implementation remains colocated here.
// eslint-disable-next-line react-refresh/only-export-components
export function useStudentSubscriptions({
  includeHistory = false,
}: UseStudentSubscriptionsOptions = {}) {
  const { instance, accounts, inProgress } = useMsal()
  const [currentSubscription, setCurrentSubscription] = useState<StudentSubscription | null>(null)
  const [history, setHistory] = useState<StudentSubscription[]>([])
  const [plans, setPlans] = useState<StudentSubscriptionPlan[]>([])
  const [isLoading, setIsLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [isMutating, setIsMutating] = useState(false)
  const [mutationError, setMutationError] = useState<string | null>(null)
  const [reloadKey, setReloadKey] = useState(0)

  const reload = useCallback(() => {
    setIsLoading(true)
    setError(null)
    setReloadKey(key => key + 1)
  }, [])

  useEffect(() => {
    if (inProgress !== InteractionStatus.None) return

    let isCurrent = true
    const load = async () => {
      try {
        const [current, availablePlans, subscriptionHistory] = await Promise.all([
          requestStudentSubscriptionApi<StudentSubscription>(
            instance,
            accounts,
            studentSubscriptionPaths.current,
          ),
          requestStudentSubscriptionApi<StudentSubscriptionPlan[]>(
            instance,
            accounts,
            studentSubscriptionPaths.plans,
          ),
          includeHistory
            ? requestStudentSubscriptionApi<StudentSubscription[]>(
              instance,
              accounts,
              studentSubscriptionPaths.history,
            )
            : Promise.resolve([]),
        ])
        if (!isCurrent) return
        setCurrentSubscription(current)
        setPlans(availablePlans)
        setHistory(subscriptionHistory)
      } catch (loadError) {
        if (isCurrent) {
          setError(loadError instanceof Error ? loadError.message : 'Unable to load subscription details.')
        }
      } finally {
        if (isCurrent) setIsLoading(false)
      }
    }

    void load()
    return () => {
      isCurrent = false
    }
  }, [accounts, includeHistory, inProgress, instance, reloadKey])

  const mutateSubscription = useCallback(async (path: string, body?: string) => {
    setIsMutating(true)
    setMutationError(null)
    try {
      await requestStudentSubscriptionApi<StudentSubscription>(instance, accounts, path, {
        method: 'POST',
        ...(body ? { body } : {}),
      })
      reload()
      return true
    } catch (mutationFailure) {
      setMutationError(
        mutationFailure instanceof Error ? mutationFailure.message : 'Unable to update your subscription.',
      )
      return false
    } finally {
      setIsMutating(false)
    }
  }, [accounts, instance, reload])

  const changePlan = useCallback(
    (planId: number) => mutateSubscription(
      studentSubscriptionPaths.changePlan,
      JSON.stringify({ plan_id: planId }),
    ),
    [mutateSubscription],
  )

  const cancelSubscription = useCallback(
    (subscriptionId: number) => mutateSubscription(studentSubscriptionPaths.cancel(subscriptionId)),
    [mutateSubscription],
  )

  return {
    cancelSubscription,
    changePlan,
    currentSubscription,
    error,
    history,
    isLoading,
    isMutating,
    mutationError,
    plans,
    reload,
  }
}

const formatPrice = (price: number, currency: string) =>
  new Intl.NumberFormat('en-AU', {
    style: 'currency',
    currency,
    minimumFractionDigits: 2,
  }).format(price)

const formatDate = (date: string | null) =>
  date
    ? new Date(date).toLocaleDateString('en-AU', {
      day: 'numeric',
      month: 'short',
      year: 'numeric',
    })
    : null

const billingPeriodLabel = (plan: StudentSubscriptionPlan) => {
  const interval = plan.interval_count === 1 ? plan.billing_interval : `${plan.billing_interval}s`
  return plan.interval_count === 1 ? interval : `${plan.interval_count} ${interval}`
}

const submissionAllowance = (plan: StudentSubscriptionPlan) => {
  const period = plan.billing_interval === 'month'
    ? 'per month'
    : plan.billing_interval === 'year'
      ? 'per year'
      : 'per billing period'
  return plan.submissions_per_period === null
    ? `Unlimited exam submissions ${period}`
    : `${plan.submissions_per_period} exam submissions ${period}`
}

const planFeatures = (plan: StudentSubscriptionPlan) => {
  switch (plan.name.toLowerCase()) {
    case 'free':
      return [
        submissionAllowance(plan),
        'Overall band score and overall feedback only (no criteria breakdown)',
        'No human-review requests',
        'Last 5 submissions kept in history',
      ]
    case 'starter':
      return [
        submissionAllowance(plan),
        'Full feedback, including a criteria breakdown',
        'Teacher-review requests available',
        '12 months of submission history',
      ]
    case 'pro':
      return [
        submissionAllowance(plan),
        'Full feedback with a criteria breakdown',
        'Teacher-review requests available',
        'Full submission history for as long as the subscription is active',
      ]
    default:
      return [submissionAllowance(plan)]
  }
}

const subscriptionPeriod = (subscription: StudentSubscription) => {
  const start = formatDate(subscription.started_at)
  const endDate = subscription.status_name === 'Active'
    ? subscription.expires_at
    : subscription.ended_at ?? subscription.cancelled_at ?? subscription.expires_at
  const end = formatDate(endDate)
  if (!start) return 'Dates unavailable'
  if (!end) return `${start} · No expiry date`
  return `${start} – ${end}`
}

function Subscriptions({ firstName }: SubscriptionProps) {
  const {
    cancelSubscription,
    changePlan,
    currentSubscription,
    error,
    history,
    isLoading,
    isMutating,
    mutationError,
    plans,
  } = useStudentSubscriptions({ includeHistory: true })
  const [isPlanDialogOpen, setIsPlanDialogOpen] = useState(false)
  const [pendingPlan, setPendingPlan] = useState<StudentSubscriptionPlan | null>(null)
  const [isCancelDialogOpen, setIsCancelDialogOpen] = useState(false)

  const currentPlan = plans.find(plan => plan.id === currentSubscription?.plan_id)
  const paidSubscription = Boolean(
    currentSubscription
      && currentSubscription.status_name === 'Active'
      && currentSubscription.plan_name.toLowerCase() !== 'free',
  )

  const confirmPlanChange = async () => {
    if (!pendingPlan) return
    if (await changePlan(pendingPlan.id)) {
      setPendingPlan(null)
      setIsPlanDialogOpen(false)
    }
  }

  const confirmCancellation = async () => {
    if (!currentSubscription) return
    if (await cancelSubscription(currentSubscription.id)) {
      setIsCancelDialogOpen(false)
    }
  }

  return (
    <div className="subscription-grid">
      <section className="subscription-card subscription-current-card">
        <h2>Current Plan for {firstName}</h2>
        {isLoading ? (
          <p role="status">Loading subscription details...</p>
        ) : error ? (
          <p className="subscription-error" role="alert">{error}</p>
        ) : currentSubscription ? (
          <div className="subscription-current-layout">
            <div className="subscription-plan">
              <div className="subscription-plan-header">
                <div>
                  <p className="subscription-plan-name">{currentSubscription.plan_name} Plan</p>
                  {!currentPlan && (
                    <p className="subscription-plan-description">Plan details are unavailable.</p>
                  )}
                </div>
                <span className="subscription-active-badge">{currentSubscription.status_name}</span>
              </div>
              {currentPlan && (
                <ul className="subscription-plan-features">
                  {planFeatures(currentPlan).map(feature => <li key={feature}>{feature}</li>)}
                </ul>
              )}
              {currentPlan && (
                <p className="subscription-price">
                  {formatPrice(currentPlan.price, currentPlan.currency)}
                  {currentPlan.billing_interval !== 'once' && (
                    <span>/{billingPeriodLabel(currentPlan)}</span>
                  )}
                </p>
              )}
              <p className="subscription-next-billing">
                {currentSubscription.status_name === 'Active' && paidSubscription
                  ? `Renews or expires ${formatDate(currentSubscription.expires_at) ?? 'date unavailable'}`
                  : `Started ${formatDate(currentSubscription.started_at) ?? 'date unavailable'}`}
              </p>
              {currentSubscription.expires_at === null && paidSubscription && (
                <p className="subscription-next-billing" role="alert">
                  Expiry information is unavailable for this paid plan.
                </p>
              )}
            </div>
            <div className="subscription-actions">
              <button
                type="button"
                className="subscription-action-button subscription-change-button"
                disabled={isMutating}
                onClick={() => setIsPlanDialogOpen(true)}
              >
                Change Plan
              </button>
              <button
                type="button"
                className="subscription-action-button subscription-cancel-button"
                disabled={!paidSubscription || isMutating}
                onClick={() => setIsCancelDialogOpen(true)}
              >
                Cancel Subscription
              </button>
            </div>
          </div>
        ) : (
          <p role="alert">No current subscription was returned.</p>
        )}
        {mutationError && <p className="subscription-error" role="alert">{mutationError}</p>}
      </section>

      <section className="subscription-card subscription-history-card">
        <h2>Subscription History</h2>
        {isLoading ? (
          <p role="status">Loading subscription history...</p>
        ) : error ? (
          <p className="subscription-error" role="alert">{error}</p>
        ) : history.length ? (
          <div className="subscription-history-list">
            {history.map(subscription => (
              <div key={subscription.id} className="subscription-history-row">
                <div>
                  <p className="subscription-history-plan">{subscription.plan_name} Plan</p>
                  <p className="subscription-history-period">{subscriptionPeriod(subscription)}</p>
                </div>
                <span className={`subscription-history-status${subscription.status_name === 'Active' ? ' is-active' : ''}`}>
                  {subscription.status_name}
                </span>
              </div>
            ))}
          </div>
        ) : (
          <p>No subscription history is available.</p>
        )}
      </section>

      {isPlanDialogOpen && (
        <div
          className="subscription-dialog-backdrop"
          onMouseDown={event => {
            if (event.target === event.currentTarget && !isMutating) setIsPlanDialogOpen(false)
          }}
        >
          <section
            className="subscription-plan-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="subscription-plan-dialog-title"
          >
            <div className="subscription-dialog-heading">
              <div>
                <h2 id="subscription-plan-dialog-title">Choose a plan</h2>
                <p>Plan changes take effect immediately. Prices are in AUD.</p>
              </div>
              <button
                type="button"
                className="subscription-dialog-close"
                aria-label="Close plan options"
                disabled={isMutating}
                onClick={() => setIsPlanDialogOpen(false)}
              >
                ×
              </button>
            </div>
            {plans.length ? (
              <div className="subscription-plan-options">
                {plans.map(plan => (
                  <article
                    key={plan.id}
                    className={`subscription-option${plan.id === currentSubscription?.plan_id ? ' is-current' : ''}`}
                  >
                    <div className="subscription-option-heading">
                      <h3>{plan.name}</h3>
                      <strong>
                        {formatPrice(plan.price, plan.currency)}
                        {plan.billing_interval !== 'once' && (
                          <span>/{billingPeriodLabel(plan)}</span>
                        )}
                      </strong>
                    </div>
                    <ul>
                      {planFeatures(plan).map(feature => <li key={feature}>{feature}</li>)}
                    </ul>
                    {plan.id === currentSubscription?.plan_id ? (
                      <span className="subscription-current-label">Current plan</span>
                    ) : (
                      <button
                        type="button"
                        className="subscription-action-button"
                        disabled={isMutating}
                        onClick={() => setPendingPlan(plan)}
                      >
                        {isMutating ? 'Updating...' : `Select ${plan.name}`}
                      </button>
                    )}
                  </article>
                ))}
              </div>
            ) : (
              <p role="alert">No active plans are available.</p>
            )}
            {mutationError && <p className="subscription-error" role="alert">{mutationError}</p>}
          </section>
        </div>
      )}

      {pendingPlan && (
        <div
          className="subscription-dialog-backdrop subscription-confirmation-backdrop"
          onMouseDown={event => {
            if (event.target === event.currentTarget && !isMutating) setPendingPlan(null)
          }}
        >
          <section
            className="subscription-confirmation-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="subscription-confirmation-title"
          >
            <h2 id="subscription-confirmation-title">Confirm plan change</h2>
            <p>
              Change to the {pendingPlan.name} plan? This takes effect immediately.
            </p>
            <p>
              Your new allowance will be {submissionAllowance(pendingPlan).toLowerCase()}.
            </p>
            {mutationError && <p className="subscription-error" role="alert">{mutationError}</p>}
            <div className="subscription-confirmation-actions">
              <button
                type="button"
                className="subscription-action-button"
                disabled={isMutating}
                onClick={() => setPendingPlan(null)}
              >
                Back
              </button>
              <button
                type="button"
                className="subscription-action-button subscription-change-button"
                disabled={isMutating}
                onClick={() => void confirmPlanChange()}
              >
                {isMutating ? 'Changing plan...' : 'Confirm change'}
              </button>
            </div>
          </section>
        </div>
      )}

      {isCancelDialogOpen && (
        <div
          className="subscription-dialog-backdrop subscription-confirmation-backdrop"
          onMouseDown={event => {
            if (event.target === event.currentTarget && !isMutating) setIsCancelDialogOpen(false)
          }}
        >
          <section
            className="subscription-confirmation-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="subscription-cancel-title"
          >
            <h2 id="subscription-cancel-title">Cancel subscription?</h2>
            <p>
              Your paid plan will be cancelled and your subscription will switch to Free immediately.
            </p>
            {mutationError && <p className="subscription-error" role="alert">{mutationError}</p>}
            <div className="subscription-confirmation-actions">
              <button
                type="button"
                className="subscription-action-button"
                disabled={isMutating}
                onClick={() => setIsCancelDialogOpen(false)}
              >
                Keep subscription
              </button>
              <button
                type="button"
                className="subscription-action-button subscription-cancel-button"
                disabled={isMutating}
                onClick={() => void confirmCancellation()}
              >
                {isMutating ? 'Cancelling...' : 'Confirm cancellation'}
              </button>
            </div>
          </section>
        </div>
      )}
    </div>
  )
}

export default Subscriptions
