import './WelcomeBanner.css'

export interface StudentSummary {
  totalSubmissions: number
  averageBandScore: number | null
  personalBest: number | null
}

interface WelcomeBannerProps {
  firstName: string
  role: string
  userID: number
  // Supply this when dashboard summary data is available; the banner does not fetch it.
  studentSummary?: StudentSummary | null
}

// Use explicit empty-history values until a summary is supplied.
const emptySummary: StudentSummary = {
  totalSubmissions: 0,
  averageBandScore: null,
  personalBest: null,
}

// A missing score means there is no graded submission for that statistic yet.
function formatBand(score: number | null) {
  return score === null ? 'N/A' : score.toFixed(1)
}

function WelcomeBanner({
  firstName,
  role,
  userID,
  studentSummary,
}: WelcomeBannerProps) {
  const now = new Date()
  const currentDate = new Intl.DateTimeFormat(undefined, {
    weekday: 'long',
    month: 'long',
    day: 'numeric',
    year: 'numeric',
  }).format(now)
  const greeting = now.getHours() < 12 ? 'Good morning' : 'Good afternoon'
  // Keep the same display shape for empty history and supplied summary data.
  const summary = studentSummary ?? emptySummary
  const summaryItems = [
    [String(summary.totalSubmissions), 'Current Submissions'],
    [formatBand(summary.averageBandScore), 'Remaining Submissions'],
    [formatBand(summary.personalBest), 'Remaining Reviews'],
  ]

  return (
    <section className="welcome-banner" aria-label="Welcome">
      <div
        className="welcome-background"
        style={{
          background:
            'linear-gradient(135deg, #1D4ED8 0%, #2563EB 70%, #3B82F6 100%)',
        }}
      >
        <div
          className="background"
          style={{ background: 'white', transform: 'translate(30%,-40%)' }}
        />
        <p className="Date-msg">{currentDate}</p>
        <h1 className="Welcome-msg">
          {greeting}, {firstName} {userID}.
        </h1>
        {/* Student specific details */}
        {role === 'student' && (
          <>
            <p className="Date-msg">
              You've submitted a total of {summary.totalSubmissions} essays. Average band:{' '}
              {formatBand(summary.averageBandScore)}
            </p>
            <div className="score-summary">
              {summaryItems.map(([value, label]) => (
                <div key={label}>
                  <p className="Welcome-msg">{value}</p>
                  <p className="Date-msg">{label}</p>
                </div>
              ))}
            </div>
          </>
        )}
        {/* Teacher and admin specific details */}
        {role === 'teacher' && (
          <p className="Date-msg">
            You have 3 pending reviews and 2 new messages.
          </p>
        )}

        {role === 'admin' && (
          <p className="Date-msg">
            You have 5 new notifications and 1 pending approval.
          </p>
        )}
      </div>
    </section>
  )
}

export default WelcomeBanner
