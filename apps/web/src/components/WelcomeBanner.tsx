import './WelcomeBanner.css'

export interface StudentSummary {
  totalSubmissions: number
  averageBandScore: number | null
  personalBest: number | null
}

export interface TeacherSummary {
  activeStudents: number
  totalSubmissions: number
  averageBandScore: number | null
  pendingReviews: number
}

interface WelcomeBannerProps {
  firstName: string
  role: string
  userID: number
  // Supply this when dashboard summary data is available; the banner does not fetch it.
  studentSummary?: StudentSummary | null
  teacherSummary?: TeacherSummary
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
  teacherSummary,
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
  const teacherSummaryItems = teacherSummary
    ? [
        [String(teacherSummary.activeStudents), 'Active Students'],
        [String(teacherSummary.totalSubmissions), 'Total Submissions'],
        [teacherSummary.averageBandScore?.toFixed(1) ?? 'N/A', 'Cohort Avg Band'],
      ]
    : []

  return (
    <section className={`welcome-banner${role === 'teacher' ? ' welcome-banner--teacher' : ''}`} aria-label="Welcome">
      <div
        className="welcome-background"
        style={{
          background:
            role === 'teacher'
              ? 'linear-gradient(135deg, #065F46 0%, #059669 70%, #10B981 100%)'
              : 'linear-gradient(135deg, #1D4ED8 0%, #2563EB 70%, #3B82F6 100%)',
        }}
      >
        <div
          className="background"
          style={{ background: 'white', transform: 'translate(30%,-40%)' }}
        />
        <p className="Date-msg">{currentDate}</p>
        <h1 className="Welcome-msg">
            {role === 'teacher' ? `Welcome back, ${firstName}.` : `${greeting}, ${firstName} ${userID}.`}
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
          <>
            <p className="Date-msg">
              {teacherSummary
                ? teacherSummary.pendingReviews > 0
                  ? `${teacherSummary.pendingReviews} submission${teacherSummary.pendingReviews === 1 ? '' : 's'} flagged for review.`
                  : 'No disputes pending.'
                : 'Review your students’ latest submissions and progress.'}
            </p>
            {teacherSummaryItems.length > 0 && (
              <div className="score-summary teacher-summary">
                {teacherSummaryItems.map(([value, label]) => (
                  <div key={label}>
                    <p className="Welcome-msg">{value}</p>
                    <p className="Date-msg">{label}</p>
                  </div>
                ))}
              </div>
            )}
          </>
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
