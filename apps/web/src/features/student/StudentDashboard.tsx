import { Fragment } from 'react'
import { useNavigate } from 'react-router-dom'
import WelcomeBanner from '../../components/WelcomeBanner'
import ScoreTrend from '../../components/ScoreTrend'
import SubmissionDetail from '../../components/SubmissionDetail'
import {
  type SubmissionGradingState,
  useSubmissionHistory,
} from './useSubmissionHistory'

interface StudentDashboardProps {
  firstName: string
  userID: number
}

// Keep the dashboard's labels and colors aligned with the grading states returned by the API.
const bandScoreClass = (score: number) =>
  score >= 7.5
    ? 'band-score--excellent'
    : score >= 7
      ? 'band-score--strong'
      : score >= 6
        ? 'band-score--developing'
        : 'band-score--needs-work'

const formatBand = (score: number | null) =>
  typeof score === 'number' ? score.toFixed(1) : '—'

const formatDate = (date: string | null) =>
  date
    ? new Date(date).toLocaleDateString('en-AU', {
        day: 'numeric',
        month: 'short',
        year: 'numeric',
      })
    : '—'

const formatLabel = (value: string) =>
  value.replaceAll('_', ' ').replace(/\b\w/g, character => character.toUpperCase())

const gradingStatus = (state: SubmissionGradingState) => {
  switch (state) {
    case 'pending':
      return { label: 'Pending', className: 'submission-status--pending' }
    case 'failed':
      return { label: 'Failed', className: 'submission-status--failed' }
    case 'ai_graded':
      return { label: 'AI Feedback', className: 'submission-status--feedback' }
    case 'partially_reviewed':
      return { label: 'Review in Progress', className: 'submission-status--pending' }
    case 'human_reviewed':
      return { label: 'Teacher Feedback', className: 'submission-status--feedback' }
  }
}

function StudentDashboard({
  firstName,
  userID,
}: StudentDashboardProps) {
  const navigate = useNavigate()
  const accent = '#2563EB'
  const {
    detailError,
    expandedRow,
    isLoadingSubmissions,
    loadingDetailId,
    retrySubmissionDetail,
    retrySubmissions,
    sortedAttempts,
    submissionDetails,
    submissionError,
    toggleAttemptRow,
    trendPoints,
  } = useSubmissionHistory()
  const requestReview = () => {
    window.alert('Requesting teacher review is not available yet.')
  }

  return (
    <main className="student-dashboard">
      <WelcomeBanner firstName={firstName} role="student" userID={userID} />

      <div className="student-dashboard-header">
        <h2 className="past-submissions-heading">Past Submissions</h2>
        <button
          onClick={() => navigate('exam')}
          className="start-exam-button"
          style={{ background: accent }}
        >
          <span>✏️</span> Start New Exam
        </button>
      </div>

      <div className="student-history">
        <div className="exam-attempts-card">
          <div className="exam-attempt-table-scroll">
            <table className="exam-attempt-table">
              <thead>
                <tr>
                  {['Date', 'Type', 'Task 1', 'Task 2', 'Overall', 'Status'].map(heading => (
                    <th key={heading} scope="col">{heading}</th>
                  ))}
                  <th scope="col" aria-label="Expand attempt" />
                </tr>
              </thead>
              <tbody>
                {/* Show loading, API errors, and empty history as distinct table states. */}
                {isLoadingSubmissions && (
                  <tr>
                    <td className="attempt-empty-state" colSpan={7} role="status">
                      Loading submissions...
                    </td>
                  </tr>
                )}
                {!isLoadingSubmissions && submissionError && (
                  <tr>
                    <td className="attempt-empty-state" colSpan={7}>
                      <p role="alert">{submissionError}</p>
                      <button type="button" onClick={retrySubmissions}>
                        Retry
                      </button>
                    </td>
                  </tr>
                )}
                {!isLoadingSubmissions && !submissionError && sortedAttempts.length === 0 && (
                  <tr>
                    <td className="attempt-empty-state" colSpan={7}>
                      No historic submissions available.
                    </td>
                  </tr>
                )}
                {!isLoadingSubmissions && !submissionError && sortedAttempts.map((attempt, index) => {
                  const isExpanded = expandedRow === attempt.submission_id
                  const detailsId = `${attempt.submission_id}-details`
                  const isLast = index === sortedAttempts.length - 1
                  const status = gradingStatus(attempt.grading_state)
                  const canRequestReview = attempt.grading_state === 'ai_graded'
                  const detail = submissionDetails[attempt.submission_id]

                  return (
                    <Fragment key={attempt.submission_id}>
                      {/* Each summary row is keyboard-expandable; details are requested only when opened. */}
                      <tr
                        className={`attempt-row${isExpanded ? ' is-expanded' : ''}${isLast && !isExpanded ? ' is-last' : ''}`}
                        onClick={() => toggleAttemptRow(attempt.submission_id)}
                        onKeyDown={event => {
                          if (event.key === 'Enter' || event.key === ' ') {
                            event.preventDefault()
                            toggleAttemptRow(attempt.submission_id)
                          }
                        }}
                        tabIndex={0}
                        aria-expanded={isExpanded}
                        aria-controls={detailsId}
                      >
                        <td>{formatDate(attempt.submitted_at ?? attempt.started_at)}</td>
                        <td>{attempt.exam_type ? formatLabel(attempt.exam_type) : '—'}</td>
                        <td className={`band-score ${typeof attempt.task_1.overall_band === 'number' ? bandScoreClass(attempt.task_1.overall_band) : ''}`}>
                          {formatBand(attempt.task_1.overall_band)}
                        </td>
                        <td className={`band-score ${typeof attempt.task_2.overall_band === 'number' ? bandScoreClass(attempt.task_2.overall_band) : ''}`}>
                          {formatBand(attempt.task_2.overall_band)}
                        </td>
                        <td className={`band-score ${typeof attempt.overall_band === 'number' ? bandScoreClass(attempt.overall_band) : ''}`}>
                          {formatBand(attempt.overall_band)}
                        </td>
                        <td>
                          <span
                            className={`submission-status ${status.className}`}
                            role="status"
                          >
                            {status.label}
                          </span>
                        </td>
                        <td className="attempt-expand-indicator" aria-hidden="true">{isExpanded ? '▲' : '▼'}</td>
                      </tr>
                      {isExpanded && (
                        <tr id={detailsId} className="attempt-details-row">
                          <td colSpan={7}>
                            {/* The detail response includes each task's writing and latest grading result. */}
                            {loadingDetailId === attempt.submission_id && (
                              <p role="status">Loading submission details...</p>
                            )}
                            {detailError?.id === attempt.submission_id && (
                              <div role="alert">
                                <p>{detailError.message}</p>
                                <button type="button" onClick={retrySubmissionDetail}>
                                  Retry
                                </button>
                              </div>
                            )}
                            {detail && (
                              <>
                                <SubmissionDetail detail={detail} />
                                <div className="review-button-container">
                                  <span
                                    className="review-button-tooltip"
                                    tabIndex={0}
                                    aria-describedby={`${attempt.submission_id}-review-tooltip`}
                                  >
                                    <button
                                      type="button"
                                      disabled={!canRequestReview}
                                      onClick={event => {
                                        event.stopPropagation()
                                        requestReview()
                                      }}
                                      className={`review-button${canRequestReview ? '' : ' is-disabled'}`}
                                    >
                                      Request Teacher Review
                                    </button>
                                    <span
                                      id={`${attempt.submission_id}-review-tooltip`}
                                      className="review-button-tooltip-text"
                                      role="tooltip"
                                    >
                                      Teacher reviews are only available on AI Feedback and can only be requested once.
                                    </span>
                                  </span>
                                </div>
                              </>
                            )}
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

      <div className="score-trend-card">
        <ScoreTrend points={trendPoints} />
      </div>
    </main>
  )
}

export default StudentDashboard
