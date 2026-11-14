import './WelcomeBanner.css'

export interface StudentSummary {
  totalSubmissions: number | null
  monthlySubmissions: number | null
  submissionLimit?: number | null
  submissionLimitKnown?: boolean
  averageBandScore: number | null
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
  // Supply this when dashboard summary data is available; the banner does not fetch it.
  studentSummary?: StudentSummary | null
  studentSummaryLoading?: boolean
  studentSummaryError?: boolean
  studentPeriodSubmissionsLoading?: boolean
  studentPeriodSubmissionsError?: boolean
  studentSubscriptionLoading?: boolean
  studentSubscriptionError?: boolean
  studentRemainingReviews?: number | null
  studentReviewUsageLoading?: boolean
  studentReviewUsageError?: boolean
  teacherSummary?: TeacherSummary
}

const emptySummary: StudentSummary = {
  totalSubmissions: 0,
  monthlySubmissions: 0,
  submissionLimit: null,
  submissionLimitKnown: false,
  averageBandScore: null,
}

function formatBand(score: number | null) {
  return score === null ? 'N/A' : score.toFixed(1)
}

function formatSummaryValue(value: number | null, loading: boolean, error: boolean) {
  if (loading) return '…'
  if (error) return '—'
  return value === null ? 'N/A' : String(value)
}

function WelcomeBanner({
  firstName,
  role,
  studentSummary,
  studentSummaryLoading = false,
  studentSummaryError = false,
  studentPeriodSubmissionsLoading = studentSummaryLoading,
  studentPeriodSubmissionsError = studentSummaryError,
  studentSubscriptionLoading = false,
  studentSubscriptionError = false,
  studentRemainingReviews = null,
  studentReviewUsageLoading = false,
  studentReviewUsageError = false,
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
  const summary = studentSummary ?? emptySummary
  const remainingSubmissions = !summary.submissionLimitKnown || summary.monthlySubmissions === null
    ? null
    : summary.submissionLimit == null
      ? 'Unlimited'
      : Math.max(0, summary.submissionLimit - summary.monthlySubmissions)
  const teacherSummaryItems = teacherSummary
    ? [
        [String(teacherSummary.activeStudents), 'Active Students'],
        [String(teacherSummary.totalSubmissions), 'Total Submissions'],
        [teacherSummary.averageBandScore?.toFixed(1) ?? 'N/A', 'Cohort Avg Band'],
      ]
    : []
  const subscriptionValue = (value: number | string | null) => {
    if (studentSubscriptionLoading) return '…'
    if (studentSubscriptionError) return '—'
    return value === null ? 'N/A' : String(value)
  }
  const summaryItems = [
    [
      formatSummaryValue(
        summary.monthlySubmissions,
        studentPeriodSubmissionsLoading,
        studentPeriodSubmissionsError,
      ),
      'Current Period Submissions',
    ],
    [
      studentSummaryError
        ? '—'
        : subscriptionValue(studentSummaryLoading ? null : remainingSubmissions),
      'Remaining Submissions',
    ],
  ]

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
            {role === 'teacher' ? `Welcome back, ${firstName}.` : `${greeting}, ${firstName}.`}
        </h1>
        {/* Student specific details */}
        {role === 'student' && (
          <>
            <p className="Date-msg">
              {studentSummaryError
                ? 'Submission statistics could not be loaded.'
                : `You've submitted a total of ${formatSummaryValue(summary.totalSubmissions, studentSummaryLoading, studentSummaryError)} essays. Average band: ${
                  studentSummaryLoading || studentSummaryError
                    ? formatSummaryValue(null, studentSummaryLoading, studentSummaryError)
                    : formatBand(summary.averageBandScore)
                }`}
            </p>
            {studentSubscriptionError && (
              <p className="Date-msg" role="alert">Subscription details could not be loaded.</p>
            )}
            <div className="score-summary">
              {summaryItems.map(([value, label]) => (
                <div key={label}>
                  <p className="Welcome-msg">{value}</p>
                  <p className="Date-msg">{label}</p>
                </div>
              ))}
              <div>
                <p className="Welcome-msg">
                  {studentReviewUsageLoading
                    ? '…'
                    : studentReviewUsageError
                      ? '—'
                      : studentRemainingReviews === null
                        ? 'N/A'
                        : String(studentRemainingReviews)}
                </p>
                <p className="Date-msg">Remaining Reviews</p>
              </div>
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
