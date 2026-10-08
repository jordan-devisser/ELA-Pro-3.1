import { Fragment, useState } from 'react'

interface StudentDashboardProps {
  firstName: string
  userID: number
}

function StudentDashboard({
  firstName,
  userID,

}: StudentDashboardProps) {
  const accent = '#2563EB'
  const now = new Date()
  const currentDate = new Intl.DateTimeFormat(undefined, {
    weekday: 'long',
    month: 'long',
    day: 'numeric',
    year: 'numeric',
  }).format(now)
  const greeting = now.getHours() < 12 ? 'Good morning' : 'Good afternoon'
  const [activeTab, setActiveTab] = useState<'history' | 'subscription'>('history')
  const [expandedRow, setExpandedRow] = useState<number | null>(null)
  const placeholderAttempts = [1, 2]
  
  // FIX THIS PROPERLY ONCE EXAM.TSX IS SETUP FOR REDIRECT
  const onStartExam = () => {
    window.alert('Starting a new exam is not available yet.')
  }

  const requestReview = () => {
    window.alert('Requesting teacher review is not available yet.')
  }

  const subscriptions = () => {
    window.alert('Subscription related functions are not available yet.')
  }

  const toggleAttemptRow = (rowId: number) => {
    setExpandedRow(current => current === rowId ? null : rowId)
  }

  return (
    <main className="student-dashboard">
      {/* OLD CODE - DELETE LATER
      <h1>Student Dashboard</h1>
      */}

      {/* Welcome banner */}
      {/* MAKE SURE ALL THE HARDCODED VALUES ARE REPLACED WITH ACCURATE VALUES FROM DATABASE */}
      <div className="welcome-background" style={{ background: 'linear-gradient(135deg, #1D4ED8 0%, #2563EB 70%, #3B82F6 100%)' }}>
        <div className="background" style={{ background: 'white', transform: 'translate(30%,-40%)' }} />
        <p className="Date-msg">{currentDate}</p>
        <h1 className="Welcome-msg">{greeting}, {firstName}.</h1>
        <p className="Date-msg">You've submitted 4 essays this month. Average band: 6.75</p>
        <div className="score-summary">
          {[['41', 'Total Submissions'], ['6.75', 'Avg Band Score'], ['7.5', 'Personal Best']].map(([v, l]) => (
            <div key={l}><p className="Welcome-msg">{v}</p><p className="Date-msg">{l}</p></div>
          ))}
        </div>
      </div>

      {/* Tabs + Start Exam button */}
      <div className="dashboard-tabs">
        <div className="dashboard-tab-buttons">
          {([['history', 'Past Submissions'], ['subscription', 'Subscription']] as const).map(([id, label]) => (
            <button key={id} onClick={() => setActiveTab(id)} className="selected-tab" style={activeTab === id ? { background: accent, color: 'white' } : { color: '#6B7280' }}>
              {label}
            </button>
          ))}
        </div>
        <button
          onClick={onStartExam}
          className="start-exam-button"
          style={{ background: accent }}
        >
          <span>✏️</span> Start New Exam
        </button>
      </div>

      {/* Past Submissions */}
      {activeTab === 'history' && (
        <div className="student-history">
          {/* Exam attempt table */}
          <div className="exam-attempts-card">
            <div className="exam-attempt-table-scroll">
              <table className="exam-attempt-table">
                <thead>
                  <tr>
                    {['Date', 'ID', 'Type', 'Task 1', 'Task 2', 'Overall', 'Status'].map(h => (
                      <th key={h} scope="col">{h}</th>
                    ))}
                    <th scope="col" aria-label="Expand attempt" />
                  </tr>
                </thead>
                <tbody>
                  {placeholderAttempts.map((rowId, index) => {
                    const isExpanded = expandedRow === rowId
                    const detailsId = `attempt-${rowId}-details`
                    const isLast = index === placeholderAttempts.length - 1

                    return (
                      <Fragment key={`attempt-${rowId}`}>
                        {/* MAKE SURE THIS IS ALL FORMATTED CORRECTLY AND USES API'S/SQL QUERY TO RETRIEVE AND SORT TABLE RESULTS */}
                        <tr
                          className={`attempt-row${isExpanded ? ' is-expanded' : ''}${isLast && !isExpanded ? ' is-last' : ''}`}
                          onClick={() => toggleAttemptRow(rowId)}
                          onKeyDown={event => {
                            if (event.key === 'Enter' || event.key === ' ') {
                              event.preventDefault()
                              toggleAttemptRow(rowId)
                            }
                          }}
                          tabIndex={0}
                          aria-expanded={isExpanded}
                          aria-controls={detailsId}
                        >
                          <td>null</td>
                          <td>0</td>
                          <td>null</td>
                          <td>0</td>
                          <td>0</td>
                          <td>0</td>
                          <td>null</td>
                          <td className="attempt-expand-indicator" aria-hidden="true">{isExpanded ? '▲' : '▼'}</td>
                        </tr>
                        {isExpanded && (
                          <tr id={detailsId} className="attempt-details-row">
                            <td colSpan={8}>No further feedback available yet
                              {/* Review button — bottom-left */}
                              <div className="review-button-container">
                                <button
                                    onClick={requestReview}
                                    className="review-button"
                                  >
                                    Request Teacher Review
                                  </button>
                            </div>
                            </td>
                          </tr>
                        )}
                      </Fragment>
                    )
                  })}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* Subscription */}
      {activeTab === 'subscription' && (
        <div className="subscription-grid">
          <section className="subscription-card">
            <h2>Current Plan</h2>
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
      )}

      {/* OLD CODE - DELETE LATER
      <p>
        Logged in as {firstName} {lastName} - {role}
      </p> 
      */}      
    </main>
  )
}

export default StudentDashboard
