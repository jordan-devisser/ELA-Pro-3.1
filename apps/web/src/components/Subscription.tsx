interface SubscriptionProps {
  firstName: string
}

function Subscriptions({ firstName}: SubscriptionProps) {
    const subscriptions = () => {
        window.alert('Subscription related functions are not available yet.')
    }

    return (
        <div className="subscription-grid">
          <section className="subscription-card">
            <h2>Current Plan for {firstName}</h2>
            <div className="subscription-plan">
              <div className="subscription-plan-header">
                {/* REPLACE WITH ALL THE ACTUAL SUBSCRIPTION PLAN DATA... */}
                <div>
                  <p className="subscription-plan-name">Pro Plan</p>
                  <p className="subscription-plan-description">Unlimited submissions · AI feedback · Expert review</p>
                </div>
                {/*<Badge label="Active" color="#059669" />*/}
              </div>
              <p className="subscription-price">$29<span>/mo</span></p>
              <p className="subscription-next-billing">Next billing: Aug 22, 2026</p>
            </div>
            <div className="subscription-actions">
              <button className="subscription-action-button" onClick={subscriptions}>
                Change Plan
              </button>
              <button className="subscription-action-button subscription-cancel-button" onClick={subscriptions}>
                Cancel Subscription
              </button>
            </div>
          </section>
          <section className="subscription-card">
            <h2>Billing History</h2>
            <div className="billing-history">
              {/* REPLACE WITH ALL THE ACTUAL BILLING HISTORY DATA... OR DELETE??? */}
              {[['Jul 22, 2026', 'Pro Plan', '$29.00'], ['Jun 22, 2026', 'Pro Plan', '$29.00'], ['May 22, 2026', 'Pro Plan', '$29.00']].map(([date, plan, amt]) => (
                <div key={date} className="billing-history-row">
                  <div><p className="billing-plan-name">{plan}</p><p className="billing-date">{date}</p></div>
                  <p className="billing-amount">{amt}</p>
                </div>
              ))}
            </div>
          </section>
        </div>
    )

}

export default Subscriptions
