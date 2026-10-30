import { useState } from 'react'

interface SubscriptionProps {
  firstName: string
}

type PlanId = 'free' | 'standard' | 'premium'
type BillingPeriod = 'monthly' | 'annual'

interface SubscriptionPlan {
  id: PlanId
  name: string
  monthlyPrice: number
  annualPrice: number
  submissions: string
  feedback: string
  humanReviews: string
  history: string
}

const plans: SubscriptionPlan[] = [
  {
    id: 'free',
    name: 'Free',
    monthlyPrice: 0,
    annualPrice: 0,
    submissions: '2 exam submissions per month',
    feedback: 'Overall band score and overall feedback only; no criteria breakdown',
    humanReviews: 'No human-review requests',
    history: 'Last 5 submissions kept in history',
  },
  {
    id: 'standard',
    name: 'Standard',
    monthlyPrice: 9.99,
    annualPrice: 99,
    submissions: '30 exam submissions per month',
    feedback: 'Full feedback with Task Achievement/Response, Coherence and Cohesion, Lexical Resource, and Grammatical Range and Accuracy criteria',
    humanReviews: 'No included reviews; single human reviews cost $9.99 each',
    history: '12 months of submission history',
  },
  {
    id: 'premium',
    name: 'Premium',
    monthlyPrice: 29.99,
    annualPrice: 299,
    submissions: '100 exam submissions per month',
    feedback: 'Full feedback with Task Achievement/Response, Coherence and Cohesion, Lexical Resource, and Grammatical Range and Accuracy criteria',
    humanReviews: '3 human-review requests per month; extra reviews cost $7.99 each',
    history: 'Full submission history while the subscription is active',
  },
]

const formatPrice = (price: number) => price === 0 ? '$0' : `$${price.toFixed(2)}`

function Subscriptions({ firstName }: SubscriptionProps) {
  const [currentPlan, setCurrentPlan] = useState<PlanId>('premium')
  const [currentBillingPeriod, setCurrentBillingPeriod] = useState<BillingPeriod>('monthly')
  const [planBillingPeriod, setPlanBillingPeriod] = useState<BillingPeriod>('monthly')
  const [isPlanDialogOpen, setIsPlanDialogOpen] = useState(false)
  const selectedPlan = plans.find(plan => plan.id === currentPlan) ?? plans[0]

  const openPlanDialog = () => {
    setPlanBillingPeriod(currentBillingPeriod)
    setIsPlanDialogOpen(true)
  }

  const selectPlan = (planId: PlanId) => {
    setCurrentPlan(planId)
    setCurrentBillingPeriod(planId === 'free' ? 'monthly' : planBillingPeriod)
    setIsPlanDialogOpen(false)
  }

  const cancelSubscription = () => {
    setCurrentPlan('free')
    setCurrentBillingPeriod('monthly')
  }

  return (
    <div className="subscription-grid">
      <section className="subscription-card subscription-current-card">
        <h2>Current Plan for {firstName}</h2>
        <div className="subscription-current-layout">
          <div className="subscription-plan">
            <div className="subscription-plan-header">
              <div>
                <p className="subscription-plan-name">{selectedPlan.name} Plan</p>
                <p className="subscription-plan-description">
                  {selectedPlan.submissions}
                </p>
              </div>
              <span className="subscription-active-badge">Active</span>
            </div>
            <p className="subscription-price">
              {formatPrice(
                currentBillingPeriod === 'monthly'
                  ? selectedPlan.monthlyPrice
                  : selectedPlan.annualPrice,
              )}
              <span>/{currentBillingPeriod === 'monthly' ? 'month' : 'year'}</span>
            </p>
            {currentPlan !== 'free' && (
              <p className="subscription-next-billing">
                {currentBillingPeriod === 'monthly'
                  ? `Annual billing: ${formatPrice(selectedPlan.annualPrice)}/year (2 months free)`
                  : 'Billed annually · 2 months free'}
              </p>
            )}
            <ul className="subscription-plan-features">
              <li>{selectedPlan.feedback}</li>
              <li>{selectedPlan.humanReviews}</li>
              <li>{selectedPlan.history}</li>
            </ul>
          </div>
          <div className="subscription-actions">
            <button
              type="button"
              className="subscription-action-button subscription-change-button"
              onClick={openPlanDialog}
            >
              Change Plan
            </button>
            <button
              type="button"
              className="subscription-action-button subscription-cancel-button"
              disabled={currentPlan === 'free'}
              onClick={cancelSubscription}
            >
              Cancel Subscription
            </button>
          </div>
        </div>
      </section>

      <section className="subscription-card subscription-history-card">
        <h2>Subscription History</h2>
        <div className="subscription-history-list">
          {[
            ['Premium Plan', 'Monthly subscription · Jul 22, 2026 – Present', 'Active'],
            ['Premium Plan', 'Monthly subscription · Jun 22 – Jul 21, 2026', 'Ended'],
            ['Premium Plan', 'Monthly subscription · May 22 – Jun 21, 2026', 'Ended'],
          ].map(([plan, period, status]) => (
            <div key={period} className="subscription-history-row">
              <div>
                <p className="subscription-history-plan">{plan}</p>
                <p className="subscription-history-period">{period}</p>
              </div>
              <span className={`subscription-history-status${status === 'Active' ? ' is-active' : ''}`}>
                {status}
              </span>
            </div>
          ))}
        </div>
      </section>

      {isPlanDialogOpen && (
        <div
          className="subscription-dialog-backdrop"
          onMouseDown={event => {
            if (event.target === event.currentTarget) setIsPlanDialogOpen(false)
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
                <p>All prices are in AUD.</p>
              </div>
              <button
                type="button"
                className="subscription-dialog-close"
                aria-label="Close plan options"
                onClick={() => setIsPlanDialogOpen(false)}
              >
                ×
              </button>
            </div>
            <fieldset className="subscription-billing-toggle">
              <legend>Billing period</legend>
              <label>
                <input
                  type="radio"
                  name="subscription-billing-period"
                  checked={planBillingPeriod === 'monthly'}
                  onChange={() => setPlanBillingPeriod('monthly')}
                />
                Monthly
              </label>
              <label>
                <input
                  type="radio"
                  name="subscription-billing-period"
                  checked={planBillingPeriod === 'annual'}
                  onChange={() => setPlanBillingPeriod('annual')}
                />
                Annual <span>2 months free</span>
              </label>
            </fieldset>
            <div className="subscription-plan-options">
              {plans.map(plan => (
                <article
                  key={plan.id}
                  className={`subscription-option${plan.id === currentPlan ? ' is-current' : ''}`}
                >
                  <div className="subscription-option-heading">
                    <h3>{plan.name}</h3>
                    <strong>
                      {formatPrice(planBillingPeriod === 'monthly' ? plan.monthlyPrice : plan.annualPrice)}
                      <span>/{planBillingPeriod === 'monthly' ? 'mo' : 'yr'}</span>
                    </strong>
                  </div>
                  <ul>
                    <li>{plan.submissions}</li>
                    <li>{plan.feedback}</li>
                    <li>{plan.humanReviews}</li>
                    <li>{plan.history}</li>
                  </ul>
                  {plan.id === currentPlan && (
                    <span className="subscription-current-label">Current plan</span>
                  )}
                  {plan.id !== currentPlan && (
                    <button
                      type="button"
                      className="subscription-action-button"
                      onClick={() => selectPlan(plan.id)}
                    >
                      Select {plan.name}
                    </button>
                  )}
                </article>
              ))}
            </div>
          </section>
        </div>
      )}
    </div>
  )
}

export default Subscriptions
