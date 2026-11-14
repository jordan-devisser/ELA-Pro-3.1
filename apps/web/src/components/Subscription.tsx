import {
  InteractionRequiredAuthError,
  InteractionStatus,
  type AccountInfo,
  type IPublicClientApplication,
} from '@azure/msal-browser'
import { useMsal } from '@azure/msal-react'
import { useCallback, useEffect, useState, type KeyboardEvent } from 'react'
import { tokenRequest } from '../auth/msalConfig'
import toastService from '../services/toastService'

interface SubscriptionProps {
  firstName: string
}

interface StudentSubscription {
  id: number
  plan_id: number
  plan_name: string
  start_date: string
  expires_at: string | null
  end_date: string
  cancelled_at: string | null
  cancels_at_period_end: boolean
  scheduled_plan_id: number | null
  status_name: 'Active' | 'Cancelled' | 'Expired'
}

interface StudentSubscriptionPlan {
  id: number
  name: string
  price: number | string
  billing_interval: string
  interval_count: number
  submissions_per_month: number | null
  reviews_per_month: number | null
  extra_review_price: number | string | null
  submission_history_limit: number | null
  submission_history_months: number | null
  detailed_feedback: boolean
  is_active: boolean
}

interface StudentSubscriptionUsage {
  subscription_id: number
  plan_id: number
  plan_name: string
  billing_interval: string
  term_start: string
  term_end: string
  cancels_at_period_end: boolean
  scheduled_plan_id: number | null
  usage_period_start: string
  usage_period_end: string
  submissions: {
    used: number
    limit: number | null
  }
  reviews: {
    used: number
    limit: number | null
    included: number | null
    extra_purchased: number
    can_buy_extra: boolean
    extra_price: number | string | null
  }
  history: {
    visible_exams: number | null
    visible_months: number | null
  }
  detailed_feedback: boolean
}

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000'
const SUBSCRIPTIONS_PATH = '/api/v1/student/me/subscriptions'
const SUBSCRIPTION_USAGE_PATH = `${SUBSCRIPTIONS_PATH}/usage`
const studentSubscriptionPaths = {
  current: `${SUBSCRIPTIONS_PATH}/current`,
  history: SUBSCRIPTIONS_PATH,
  plans: '/api/v1/student/subscription-plans',
  changePlan: `${SUBSCRIPTIONS_PATH}/change-plan`,
  cancel: (subscriptionId: number) => `${SUBSCRIPTIONS_PATH}/${subscriptionId}/cancel`,
  resume: (subscriptionId: number) => `${SUBSCRIPTIONS_PATH}/${subscriptionId}/resume`,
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

  const resumeSubscription = useCallback(
    (subscriptionId: number) => mutateSubscription(studentSubscriptionPaths.resume(subscriptionId)),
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
    resumeSubscription,
  }
}

// eslint-disable-next-line react-refresh/only-export-components
export function useStudentSubscriptionUsage() {
  const { instance, accounts, inProgress } = useMsal()
  const [usage, setUsage] = useState<StudentSubscriptionUsage | null>(null)
  const [isLoading, setIsLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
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
        const result = await requestStudentSubscriptionApi<StudentSubscriptionUsage>(
          instance,
          accounts,
          SUBSCRIPTION_USAGE_PATH,
        )
        if (isCurrent) setUsage(result)
      } catch (loadError) {
        if (isCurrent) {
          setError(loadError instanceof Error ? loadError.message : 'Unable to load subscription usage.')
        }
      } finally {
        if (isCurrent) setIsLoading(false)
      }
    }

    void load()
    return () => {
      isCurrent = false
    }
  }, [accounts, inProgress, instance, reloadKey])

  return { error, isLoading, reload, usage }
}

const formatPrice = (price: number | string) =>
  new Intl.NumberFormat('en-AU', {
    style: 'currency',
    currency: 'AUD',
    minimumFractionDigits: 2,
  }).format(Number(price))

const formatDate = (date: string | null) =>
  date
    ? new Date(date).toLocaleDateString('en-AU', {
      day: 'numeric',
      month: 'short',
      year: 'numeric',
    })
    : null

const formatDateTime = (date: string | null) =>
  date
    ? new Date(date).toLocaleString('en-AU', {
      day: 'numeric',
      month: 'short',
      year: 'numeric',
      hour: 'numeric',
      minute: '2-digit',
    })
    : null

const allowanceUsage = (used: number, limit: number | null) =>
  `${used} / ${limit === null ? 'Unlimited' : limit}`

const historyAllowance = (usage: StudentSubscriptionUsage) => {
  const { visible_exams, visible_months } = usage.history
  if (visible_exams === null && visible_months === null) return 'Full history'
  if (visible_exams !== null && visible_months !== null) {
    return `Most recent ${visible_exams} exams from the last ${visible_months} months`
  }
  if (visible_exams !== null) return `Most recent ${visible_exams} exams`
  return `Last ${visible_months} months`
}

const billingPeriodLabel = (plan: StudentSubscriptionPlan) => {
  const interval = plan.interval_count === 1
    ? plan.billing_interval
    : `${plan.billing_interval}s`
  return plan.interval_count === 1 ? interval : `${plan.interval_count} ${interval}`
}

const submissionAllowance = (plan: StudentSubscriptionPlan) =>
  plan.submissions_per_month === null
    ? 'Unlimited exam submissions per month'
    : `${plan.submissions_per_month} exam submissions per month`

const planFeatures = (plan: StudentSubscriptionPlan) => [
  submissionAllowance(plan),
  plan.reviews_per_month === null
    ? 'Unlimited teacher-review requests included per month'
    : plan.reviews_per_month === 0
      ? 'No included teacher-review requests'
      : `${plan.reviews_per_month} teacher-review requests included per month`,
  plan.extra_review_price === null
    ? 'Additional teacher reviews are not available'
    : `Additional teacher reviews: ${formatPrice(plan.extra_review_price)} each`,
  plan.submission_history_limit !== null
    ? `Most recent ${plan.submission_history_limit} submissions kept in history`
    :     plan.submission_history_months !== null
      ? `${plan.submission_history_months} months of submission history`
      : 'Full submission history while the subscription is active',
    plan.detailed_feedback
      ? 'Detailed feedback with criteria breakdown'
      : 'Overall band score and feedback only; no criteria breakdown',
]

const subscriptionPeriod = (subscription: StudentSubscription) => {
  const start = formatDate(subscription.start_date)
  const endDate = subscription.status_name === 'Active'
    ? subscription.expires_at
    : subscription.end_date ?? subscription.cancelled_at ?? subscription.expires_at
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
    resumeSubscription,
  } = useStudentSubscriptions({ includeHistory: true })
  const {
    usage,
    isLoading: isLoadingUsage,
    error: usageError,
    reload: reloadUsage,
  } = useStudentSubscriptionUsage()
  const [isPlanDialogOpen, setIsPlanDialogOpen] = useState(false)
  const [pendingPlan, setPendingPlan] = useState<StudentSubscriptionPlan | null>(null)
  const [isCancelDialogOpen, setIsCancelDialogOpen] = useState(false)
  const [activeTab, setActiveTab] = useState<'current' | 'history'>('current')

  const currentPlan = plans.find(plan => plan.id === currentSubscription?.plan_id)
  const paidSubscription = Boolean(
    currentSubscription
      && currentSubscription.status_name === 'Active'
      && currentSubscription.plan_name.toLowerCase() !== 'free',
  )
  const hasPendingSubscriptionChange = Boolean(
    currentSubscription
      && currentSubscription.status_name === 'Active'
      && (currentSubscription.cancels_at_period_end || currentSubscription.scheduled_plan_id !== null),
  )

  const confirmPlanChange = async () => {
    if (!pendingPlan) return
    if (await changePlan(pendingPlan.id)) {
      toastService.success(`Subscription changed to the ${pendingPlan.name} plan.`)
      reloadUsage()
      setPendingPlan(null)
      setIsPlanDialogOpen(false)
    }
  }

  const confirmCancellation = async () => {
    if (!currentSubscription) return
    if (await cancelSubscription(currentSubscription.id)) {
      toastService.success('Subscription cancelled.')
      reloadUsage()
      setIsCancelDialogOpen(false)
    }
  }

  const resumeCurrentSubscription = async () => {
    if (!currentSubscription) return
    if (await resumeSubscription(currentSubscription.id)) {
      toastService.success('Your subscription will continue on its current plan.')
      reloadUsage()
    }
  }

  const planTiers = ['Free', 'Standard', 'Premium']
    .map(name => ({
      name,
      plans: plans.filter(plan => plan.name.toLowerCase() === name.toLowerCase()),
    }))
    .filter(tier => tier.plans.length > 0)

  const handleTabKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const tabs = Array.from(
      event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="tab"]'),
    )
    if (!(event.target instanceof HTMLButtonElement)) return
    const currentIndex = tabs.indexOf(event.target)
    if (currentIndex === -1) return

    let nextIndex: number | null = null
    if (event.key === 'ArrowRight') nextIndex = (currentIndex + 1) % tabs.length
    if (event.key === 'ArrowLeft') nextIndex = (currentIndex + tabs.length - 1) % tabs.length
    if (event.key === 'Home') nextIndex = 0
    if (event.key === 'End') nextIndex = tabs.length - 1
    if (nextIndex === null) return

    event.preventDefault()
    const nextTab = tabs[nextIndex]
    nextTab.focus()
    setActiveTab(nextTab.dataset.subscriptionTab as 'current' | 'history')
  }

  return (
    <div className="subscription-grid">
      <div
        className="subscription-tabs"
        role="tablist"
        aria-label="Subscription information"
        onKeyDown={handleTabKeyDown}
      >
        <button
          type="button"
          id="subscription-current-tab"
          role="tab"
          aria-selected={activeTab === 'current'}
          aria-controls="subscription-current-panel"
          tabIndex={activeTab === 'current' ? 0 : -1}
          data-subscription-tab="current"
          onClick={() => setActiveTab('current')}
        >
          Current Plan & Usage
        </button>
        <button
          type="button"
          id="subscription-history-tab"
          role="tab"
          aria-selected={activeTab === 'history'}
          aria-controls="subscription-history-panel"
          tabIndex={activeTab === 'history' ? 0 : -1}
          data-subscription-tab="history"
          onClick={() => setActiveTab('history')}
        >
          Subscription History
        </button>
      </div>
      <section
        className="subscription-card subscription-current-card subscription-tab-panel"
        id="subscription-current-panel"
        role="tabpanel"
        aria-labelledby="subscription-current-tab"
        tabIndex={0}
        hidden={activeTab !== 'current'}
      >
        <h2>Current Plan for {firstName}</h2>
        {isLoading ? (
          <p role="status">Loading subscription details...</p>
        ) : error ? (
          <p className="subscription-error" role="alert">{error}</p>
        ) : currentSubscription ? (
          <>
            <div className="subscription-current-layout">
            <div className={`subscription-plan${currentSubscription.cancels_at_period_end ? ' subscription-plan--cancellation-pending' : ''}`}>
              <div className="subscription-plan-header">
                <div>
                  <p className="subscription-plan-name">{currentSubscription.plan_name} Plan</p>
                  {!currentPlan && (
                    <p className="subscription-plan-description">Plan details are unavailable.</p>
                  )}
                </div>
                <span className={`subscription-active-badge${currentSubscription.cancels_at_period_end ? ' is-cancellation-pending' : ''}`}>
                  {currentSubscription.cancels_at_period_end ? 'Ending at term end' : currentSubscription.status_name}
                </span>
              </div>
              {currentPlan && (
                <p className="subscription-price">
                  {formatPrice(currentPlan.price)}
                  {currentPlan.billing_interval !== 'once' && (
                    <span>/{billingPeriodLabel(currentPlan)}</span>
                  )}
                </p>
              )}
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
              {hasPendingSubscriptionChange ? (
                <button
                  type="button"
                  className="subscription-action-button subscription-change-button"
                  disabled={isMutating}
                  onClick={() => void resumeCurrentSubscription()}
                >
                  {isMutating ? 'Resuming...' : 'Resume Subscription'}
                </button>
              ) : (
                <button
                  type="button"
                  className="subscription-action-button subscription-cancel-button"
                  disabled={!paidSubscription || isMutating}
                  onClick={() => setIsCancelDialogOpen(true)}
                >
                  Cancel Subscription
                </button>
              )}
            </div>
            </div>
            <section className="subscription-usage" aria-labelledby="subscription-usage-heading">
            <h3 id="subscription-usage-heading">Current plan usage</h3>
            {isLoadingUsage ? (
              <p role="status">Loading plan usage...</p>
            ) : usageError ? (
              <p className="subscription-error" role="alert">
                Unable to load your plan usage: {usageError}
              </p>
            ) : usage ? (
              <>
                <p className="subscription-usage-period">
                  {usage.plan_name} · Term starts {formatDate(usage.term_start) ?? 'date unavailable'}
                </p>
                <p className="subscription-usage-period">
                  Allowance period {formatDate(usage.usage_period_start) ?? 'date unavailable'} – {formatDate(usage.usage_period_end) ?? 'date unavailable'}
                </p>
                <dl className="subscription-usage-list">
                  <div>
                    <dt>Exam submissions this month</dt>
                    <dd>{allowanceUsage(usage.submissions.used, usage.submissions.limit)}</dd>
                  </div>
                  <div>
                    <dt>Teacher reviews this month</dt>
                    <dd>{allowanceUsage(usage.reviews.used, usage.reviews.limit)}</dd>
                  </div>
                  <div>
                    <dt>Included reviews</dt>
                    <dd>{usage.reviews.included === null ? 'Unlimited' : usage.reviews.included}</dd>
                  </div>
                  <div>
                    <dt>Extra reviews purchased this month</dt>
                    <dd>{usage.reviews.extra_purchased}</dd>
                  </div>
                  <div>
                    <dt>Extra review price</dt>
                    <dd>
                      {usage.reviews.can_buy_extra && usage.reviews.extra_price !== null
                        ? `${formatPrice(usage.reviews.extra_price)} each`
                        : 'Not available on this plan'}
                    </dd>
                  </div>
                  <div>
                    <dt>Allowance resets on</dt>
                    <dd>{formatDateTime(usage.usage_period_end) ?? 'Date unavailable'}</dd>
                  </div>
                  <div>
                    <dt>Submission history</dt>
                    <dd>{historyAllowance(usage)}</dd>
                  </div>
                  <div>
                    <dt>Detailed feedback</dt>
                    <dd>{usage.detailed_feedback ? 'Included' : 'Not included'}</dd>
                  </div>
                </dl>
                <p className="subscription-next-billing" role="status">
                  {usage.cancels_at_period_end ? 'Your subscription ends' : 'Your subscription renews/ends'} on {formatDate(usage.term_end) ?? 'date unavailable'}.
                </p>
                {usage.cancels_at_period_end && (
                  <p className="subscription-next-billing" role="status">
                    Your paid plan is scheduled to end on {formatDate(usage.term_end) ?? 'the end of its term'}.
                  </p>
                )}
                {!usage.cancels_at_period_end && usage.scheduled_plan_id !== null && (
                  <p className="subscription-next-billing" role="status">
                    Your plan is scheduled to change to {plans.find(plan => plan.id === usage.scheduled_plan_id)?.name ?? 'another plan'} on {formatDate(usage.term_end) ?? 'the end of its term'}.
                  </p>
                )}
              </>
            ) : (
              <p className="subscription-error" role="alert">
                Usage details are unavailable. Every student account should have an active Free plan; please contact support if this continues.
              </p>
            )}
            </section>
          </>
        ) : (
          <p role="alert">No current subscription was returned.</p>
        )}
        {mutationError && <p className="subscription-error" role="alert">{mutationError}</p>}
      </section>

      <section
        className="subscription-card subscription-history-card subscription-tab-panel"
        id="subscription-history-panel"
        role="tabpanel"
        aria-labelledby="subscription-history-tab"
        tabIndex={0}
        hidden={activeTab !== 'history'}
      >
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
            {planTiers.length ? (
              <div className="subscription-plan-options">
                {planTiers.map(tier => {
                  const tierPlan = tier.plans[0]
                  const priceOptions = tier.name === 'Free'
                    ? [tierPlan]
                    : [...tier.plans].sort((a, b) => (
                        (a.billing_interval === 'month' ? 0 : 1)
                        - (b.billing_interval === 'month' ? 0 : 1)
                      ))
                  return (
                  <article
                    key={tier.name}
                    className={`subscription-option${tier.plans.some(plan => plan.id === currentSubscription?.plan_id) ? ' is-current' : ''}`}
                  >
                    <div className="subscription-option-heading">
                      <h3>{tier.name}</h3>
                    </div>
                    <ul>
                      {planFeatures(tierPlan).map(feature => <li key={feature}>{feature}</li>)}
                    </ul>
                    <div className="subscription-plan-price-options">
                      {priceOptions.map(plan => (
                        <div className="subscription-plan-price-option" key={plan.id}>
                          <div>
                            <span className="subscription-plan-price-label">
                              {tier.name === 'Free'
                                ? 'Free'
                                : plan.billing_interval === 'year' ? 'Pay annually' : 'Pay monthly'}
                            </span>
                            <strong>
                              {formatPrice(plan.price)}
                              {plan.billing_interval !== 'once' && (
                                <span>/{billingPeriodLabel(plan)}</span>
                              )}
                            </strong>
                          </div>
                          {plan.id === currentSubscription?.plan_id ? (
                            <span className="subscription-current-label">Current plan</span>
                          ) : (
                            <button
                              type="button"
                              className="subscription-action-button"
                              disabled={isMutating}
                              onClick={() => setPendingPlan(plan)}
                            >
                              {isMutating ? 'Updating...' : `Select ${tier.name}`}
                            </button>
                          )}
                        </div>
                      ))}
                    </div>
                  </article>
                  )
                })}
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
