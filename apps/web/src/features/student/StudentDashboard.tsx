import { Fragment, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useStudentSubscriptions } from '../../components/Subscription'
import WelcomeBanner from '../../components/WelcomeBanner'
import ScoreTrend from '../../components/ScoreTrend'
import SubmissionDetail from '../../components/SubmissionDetail'
import { useExamSubmission } from './useExamSubmission'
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

const addBillingInterval = (date: Date, plan: { billing_interval: string; interval_count: number }) => {
  const monthsToAdd = plan.billing_interval === 'year'
    ? plan.interval_count * 12
    : plan.billing_interval === 'month'
      ? plan.interval_count
      : null
  if (monthsToAdd === null) return null

  const monthIndex = date.getUTCFullYear() * 12 + date.getUTCMonth() + monthsToAdd
  const year = Math.floor(monthIndex / 12)
  const month = monthIndex % 12
  const day = Math.min(date.getUTCDate(), new Date(Date.UTC(year, month + 1, 0)).getUTCDate())
  return new Date(Date.UTC(
    year,
    month,
    day,
    date.getUTCHours(),
    date.getUTCMinutes(),
    date.getUTCSeconds(),
    date.getUTCMilliseconds(),
  ))
}

const currentBillingPeriod = (
  startedAt: string,
  plan: { billing_interval: string; interval_count: number },
  now: Date,
) => {
  const start = new Date(startedAt)
  if (Number.isNaN(start.getTime())) return { start: now, end: null }

  let periodStart = start
  let periodEnd = addBillingInterval(periodStart, plan)
  while (periodEnd && periodEnd <= now) {
    periodStart = periodEnd
    periodEnd = addBillingInterval(periodStart, plan)
  }
  while (periodStart > now) {
    const previousStart = new Date(periodStart)
    if (plan.billing_interval === 'month') {
      previousStart.setUTCMonth(previousStart.getUTCMonth() - plan.interval_count)
    } else if (plan.billing_interval === 'year') {
      previousStart.setUTCFullYear(previousStart.getUTCFullYear() - plan.interval_count)
    } else {
      break
    }
    if (previousStart >= periodStart) break
    periodStart = previousStart
    periodEnd = addBillingInterval(periodStart, plan)
  }
  return { start: periodStart, end: periodEnd }
}

const formatCountdown = (seconds: number) => {
  const hours = Math.floor(seconds / 3600)
  const minutes = Math.floor((seconds % 3600) / 60)
  const remainingSeconds = seconds % 60
  return [hours, minutes, remainingSeconds]
    .map(value => value.toString().padStart(2, '0'))
    .join(':')
}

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
}: StudentDashboardProps) {
  const navigate = useNavigate()
  const accent = '#2563EB'
  const [showCurrentExamDialog, setShowCurrentExamDialog] = useState(false)
  const [showAbandonCurrentExamDialog, setShowAbandonCurrentExamDialog] = useState(false)
  const {
    exam: currentExam,
    timeRemaining,
    isLoading: isLoadingCurrentExam,
    error: currentExamError,
    isAbandoning,
    abandonExam,
  } = useExamSubmission({ autoSubmitOnTimeout: false })
  const {
    detailError,
    expandedRow,
    isLoadingSubmissions,
    loadingDetailId,
    cancelTeacherReview,
    requestTeacherReview,
    reviewActionError,
    reviewActionLoadingId,
    retrySubmissionDetail,
    retrySubmissions,
    sortedAttempts,
    submissionDetails,
    submissionError,
    toggleAttemptRow,
    trendPoints,
  } = useSubmissionHistory()
  const {
    currentSubscription,
    isLoading: isLoadingSubscription,
    error: subscriptionError,
    plans,
    reload: reloadSubscription,
  } = useStudentSubscriptions()
  const currentPlan = plans.find(plan => plan.id === currentSubscription?.plan_id)
  const planName = currentPlan?.name.toLowerCase()
  const isFreePlan = planName === 'free'
  const canViewFullFeedback = planName === 'starter' || planName === 'pro'
  const visibleAttempts = useMemo(() => {
    if (!currentPlan) return []
    if (isFreePlan) return sortedAttempts.slice(0, 5)
    if (planName === 'starter') {
      const historyStart = new Date()
      historyStart.setFullYear(historyStart.getFullYear() - 1)
      return sortedAttempts.filter(attempt => {
        const submissionDate = new Date(attempt.submitted_at ?? attempt.started_at)
        return submissionDate >= historyStart
      })
    }
    return sortedAttempts
  }, [currentPlan, isFreePlan, planName, sortedAttempts])
  const visibleSubmissionIds = useMemo(
    () => new Set(visibleAttempts.map(attempt => attempt.submission_id)),
    [visibleAttempts],
  )
  const visibleTrendPoints = useMemo(
    () => trendPoints.filter(point => visibleSubmissionIds.has(Number(point.id))),
    [trendPoints, visibleSubmissionIds],
  )
  const submissionStats = useMemo(() => {
    const now = new Date()
    const period = currentSubscription && currentPlan
      ? currentBillingPeriod(currentSubscription.started_at, currentPlan, now)
      : {
        start: new Date(now.getFullYear(), now.getMonth(), 1),
        end: new Date(now.getFullYear(), now.getMonth() + 1, 1),
      }
    const monthlySubmissions = sortedAttempts.filter(attempt => {
      if (!attempt.submitted_at) return false
      const submittedAt = new Date(attempt.submitted_at)
      return submittedAt >= period.start && (!period.end || submittedAt < period.end)
    }).length
    const scoredSubmissions = sortedAttempts.filter(
      attempt => typeof attempt.overall_band === 'number',
    )
    const averageBand = scoredSubmissions.length
      ? sortedAttempts.reduce(
        (total, attempt) => total
          + (typeof attempt.overall_band === 'number' ? attempt.overall_band : 0),
        0,
      ) / scoredSubmissions.length
      : null

    return {
      totalSubmissions: sortedAttempts.length,
      monthlySubmissions,
      averageBand,
      periodEnd: period.end,
    }
  }, [currentPlan, currentSubscription, sortedAttempts])
  const isCheckingSubmissionAllowance = isLoadingSubmissions || isLoadingSubscription
  const isSubmissionAllowanceUnavailable = Boolean(submissionError || subscriptionError)
    || (!isCheckingSubmissionAllowance && (!currentSubscription || !currentPlan))
  const hasNoRemainingSubmissions = !isCheckingSubmissionAllowance
    && !isSubmissionAllowanceUnavailable
    && currentPlan !== undefined
    && currentPlan.submissions_per_period !== null
    && submissionStats.monthlySubmissions >= currentPlan.submissions_per_period
  const canStartNewExam = !isLoadingCurrentExam
    && !isCheckingSubmissionAllowance
    && !isSubmissionAllowanceUnavailable
    && !hasNoRemainingSubmissions
  const subscriptionExpiry = currentSubscription?.expires_at
    ? new Date(currentSubscription.expires_at)
    : null
  const submissionResetDate = subscriptionExpiry && subscriptionExpiry > new Date()
    ? subscriptionExpiry
    : submissionStats.periodEnd
  const submissionLimitMessage = hasNoRemainingSubmissions
    ? `You have no remaining submissions. Your allowance resets on ${
      submissionResetDate ? formatDate(submissionResetDate.toISOString()) : 'a date unavailable for this plan'
    }.`
    : null
  const submissionAllowanceMessage = isSubmissionAllowanceUnavailable
    ? 'Your subscription allowance could not be verified. Please try again before starting a new exam.'
    : submissionLimitMessage
  const [requestCommentSubmission, setRequestCommentSubmission] = useState<number | null>(null)
  const [requestComments, setRequestComments] = useState({ task1: '', task2: '' })

  const submitReviewRequest = async (submissionId: number) => {
    const requested = await requestTeacherReview(
      submissionId,
      requestComments.task1,
      requestComments.task2,
    )
    if (requested) {
      setRequestCommentSubmission(null)
      setRequestComments({ task1: '', task2: '' })
    }
  }

  const startNewExam = () => {
    if (!canStartNewExam) return
    if (currentExam) {
      setShowCurrentExamDialog(true)
      return
    }
    navigate('exam')
  }

  const abandonAndStartNewExam = async () => {
    if (!canStartNewExam) return
    if (await abandonExam()) {
      setShowCurrentExamDialog(false)
      navigate('exam')
    }
  }

  const confirmCurrentExamAbandon = async () => {
    if (await abandonExam()) {
      setShowAbandonCurrentExamDialog(false)
    }
  }

  return (
    <main className="student-dashboard">
      <WelcomeBanner
        firstName={firstName}
        role="student"
        studentSummary={{
          totalSubmissions: isLoadingSubmissions || submissionError
            ? null
            : submissionStats.totalSubmissions,
          monthlySubmissions: isLoadingSubmissions || submissionError
            ? null
            : submissionStats.monthlySubmissions,
          submissionLimit: currentPlan?.submissions_per_period ?? null,
          submissionLimitKnown: Boolean(currentPlan),
          averageBandScore: isLoadingSubmissions || submissionError
            ? null
            : submissionStats.averageBand,
        }}
        studentSummaryLoading={isLoadingSubmissions}
        studentSummaryError={Boolean(submissionError)}
        studentSubscriptionLoading={isLoadingSubscription}
        studentSubscriptionError={Boolean(subscriptionError)}
      />

      {isLoadingCurrentExam && (
        <section className="exam-attempts-card current-exam-card" aria-label="Current exam">
          <p className="current-exam-message" role="status">Checking for an in-progress exam...</p>
        </section>
      )}
      {!isLoadingCurrentExam && currentExamError && (
        <section className="exam-attempts-card current-exam-card" aria-label="Current exam">
          <p className="current-exam-message" role="alert">{currentExamError}</p>
        </section>
      )}
      {!isLoadingCurrentExam && currentExam && (
        <section className="exam-attempts-card current-exam-card" aria-labelledby="current-exam-heading">
          <h2 id="current-exam-heading" className="current-exam-heading">Current Exam</h2>
          <div className="exam-attempt-table-scroll">
            <table className="exam-attempt-table current-exam-table">
              <thead>
                <tr>
                  {['DATE', 'TYPE', 'TASK 1 WORDS', 'TASK 2 WORDS', 'TIME REMAINING', 'STATUS'].map(heading => (
                    <th key={heading} scope="col">{heading}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td>{formatDate(currentExam.started_at)}</td>
                  <td>{currentExam.exam_type ? formatLabel(currentExam.exam_type) : '—'}</td>
                  <td>{currentExam.task_1.word_count}</td>
                  <td>{currentExam.task_2.word_count}</td>
                  <td>
                    <span
                      className="current-exam-countdown"
                      role="timer"
                      aria-label={`${formatCountdown(timeRemaining)} remaining`}
                      aria-live="off"
                    >
                      {formatCountdown(timeRemaining)}
                    </span>
                  </td>
                  <td>
                    <div className="current-exam-actions">
                      <button
                        type="button"
                        className="current-exam-abandon-button"
                        onClick={() => setShowAbandonCurrentExamDialog(true)}
                        disabled={isAbandoning}
                      >
                        Abandon
                      </button>
                      <button
                        type="button"
                        className="current-exam-resume-button"
                        onClick={() => navigate('exam')}
                      >
                        Resume
                      </button>
                    </div>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>
      )}

      <div className="student-dashboard-header">
        <h2 className="past-submissions-heading">Past Submissions</h2>
        <button
          onClick={startNewExam}
          className={`start-exam-button${hasNoRemainingSubmissions ? ' is-limit-reached' : ''}`}
          style={{ background: hasNoRemainingSubmissions ? '#9ca3af' : accent }}
          disabled={!canStartNewExam}
          aria-describedby="submission-allowance-message"
          title={submissionLimitMessage ?? undefined}
        >
          <span>✏️</span> Start New Exam
        </button>
      </div>
      {(submissionAllowanceMessage || isCheckingSubmissionAllowance) && (
        <p
          id="submission-allowance-message"
          className="current-exam-message"
          role={isSubmissionAllowanceUnavailable ? 'alert' : 'status'}
        >
          {submissionAllowanceMessage ?? 'Checking your subscription allowance before starting a new exam...'}
        </p>
      )}

      {showCurrentExamDialog && currentExam && (
        <div className="current-exam-dialog-backdrop">
          <section
            className="current-exam-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="current-exam-dialog-title"
          >
            <h2 id="current-exam-dialog-title">You have an exam in progress</h2>
            <p>Would you like to continue your previous exam or abandon it and start a new one?</p>
            <div className="current-exam-dialog-actions">
              <button
                type="button"
                className="current-exam-abandon-button"
                onClick={() => void abandonAndStartNewExam()}
                disabled={isAbandoning || !canStartNewExam}
              >
                {isAbandoning ? 'Abandoning…' : hasNoRemainingSubmissions ? 'No Submissions Remaining' : 'Abandon & Start New'}
              </button>
              <button
                type="button"
                className="current-exam-resume-button"
                onClick={() => {
                  setShowCurrentExamDialog(false)
                  navigate('exam')
                }}
              >
                Continue Previous Exam
              </button>
              <button
                type="button"
                className="current-exam-dialog-cancel"
                onClick={() => setShowCurrentExamDialog(false)}
              >
                Cancel
              </button>
            </div>
            {submissionLimitMessage && (
              <p className="current-exam-message" role="status">{submissionLimitMessage}</p>
            )}
          </section>
        </div>
      )}

      {showAbandonCurrentExamDialog && currentExam && (
        <div className="current-exam-dialog-backdrop">
          <section
            className="current-exam-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="abandon-current-exam-title"
          >
            <h2 id="abandon-current-exam-title">Abandon this exam?</h2>
            <p>This cannot be undone, and all work in this exam will be lost.</p>
            {currentExamError && <p role="alert">{currentExamError}</p>}
            <div className="current-exam-dialog-actions">
              <button
                type="button"
                className="current-exam-abandon-button"
                onClick={() => void confirmCurrentExamAbandon()}
                disabled={isAbandoning}
              >
                {isAbandoning ? 'Abandoning…' : 'Abandon exam'}
              </button>
              <button
                type="button"
                className="current-exam-dialog-cancel"
                onClick={() => setShowAbandonCurrentExamDialog(false)}
                disabled={isAbandoning}
              >
                Keep exam
              </button>
            </div>
          </section>
        </div>
      )}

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
                {(isLoadingSubmissions || isLoadingSubscription) && (
                  <tr>
                    <td className="attempt-empty-state" colSpan={7} role="status">
                    Loading submissions and subscription details...
                    </td>
                  </tr>
                )}
                {!isLoadingSubmissions && !isLoadingSubscription && (submissionError || subscriptionError) && (
                  <tr>
                    <td className="attempt-empty-state" colSpan={7}>
                    <p role="alert">
                      {submissionError ?? subscriptionError ?? 'Submission history is unavailable.'}
                    </p>
                    <button
                      type="button"
                      onClick={() => {
                        if (subscriptionError) reloadSubscription()
                        if (submissionError) retrySubmissions()
                      }}
                    >
                      Retry
                    </button>
                  </td>
                </tr>
                )}
                {!isLoadingSubmissions && !isLoadingSubscription
                && !submissionError && !subscriptionError && visibleAttempts.length === 0 && (
                  <tr>
                    <td className="attempt-empty-state" colSpan={7}>
                      No historic submissions available.
                    </td>
                  </tr>
                )}
                {!isLoadingSubmissions && !isLoadingSubscription
                  && !submissionError && !subscriptionError && visibleAttempts.map((attempt, index) => {
                  const isExpanded = expandedRow === attempt.submission_id
                  const detailsId = `${attempt.submission_id}-details`
                  const isLast = index === visibleAttempts.length - 1
                  const status = gradingStatus(attempt.grading_state)
                  const detail = submissionDetails[attempt.submission_id]
                  const reviewRequest = detail?.review_request
                  const canRequestReview = canViewFullFeedback
                    && detail !== undefined
                    && !reviewRequest
                    && detail.task_1.grading_state !== 'pending'
                    && detail.task_2.grading_state !== 'pending'
                  const canCancelReview = reviewRequest?.status === 'pending'
                    && reviewRequest.task_1.status === 'pending'
                    && reviewRequest.task_2.status === 'pending'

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
                          {reviewRequest?.status === 'pending' && (
                            <span
                              className="submission-status submission-status--pending"
                              role="status"
                            >
                              Review Requested
                            </span>
                          )}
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
                                <SubmissionDetail detail={detail} showCriteria={canViewFullFeedback} />
                                {reviewRequest ? (
                                  <section className="student-review-request" aria-label="Teacher review request">
                                    <div className="student-review-request-heading">
                                      <h3>Teacher review request</h3>
                                      <span
                                        className={`submission-status ${reviewRequest.status === 'completed' ? 'submission-status--feedback' : 'submission-status--pending'}`}
                                        role="status"
                                      >
                                        {reviewRequest.status === 'completed' ? 'Review complete' : 'Review requested'}
                                      </span>
                                    </div>
                                    <div className="student-review-request-tasks">
                                      <p>
                                        <strong>Task 1 ({reviewRequest.task_1.status}) comment:</strong>{' '}
                                        {reviewRequest.task_1.student_comment || 'No comment added.'}
                                      </p>
                                      <p>
                                        <strong>Task 2 ({reviewRequest.task_2.status}) comment:</strong>{' '}
                                        {reviewRequest.task_2.student_comment || 'No comment added.'}
                                      </p>
                                    </div>
                                    {canCancelReview ? (
                                      <button
                                        type="button"
                                        className="review-button review-button--cancel"
                                        disabled={reviewActionLoadingId === attempt.submission_id}
                                        onClick={() => void cancelTeacherReview(attempt.submission_id)}
                                      >
                                        {reviewActionLoadingId === attempt.submission_id
                                          ? 'Cancelling...'
                                          : 'Cancel Review Request'}
                                      </button>
                                    ) : reviewRequest.status === 'pending' ? (
                                      <p className="student-review-request-note">
                                        A teacher has started correcting this submission; the request can no longer be cancelled.
                                      </p>
                                    ) : null}
                                  </section>
                                ) : (
                                  <div className="review-button-container">
                                    {isFreePlan ? (
                                      <div>
                                        <button
                                          type="button"
                                          disabled
                                          className="review-button is-disabled"
                                          title="Upgrade your subscription to request a teacher review."
                                        >
                                          Request Teacher Review
                                        </button>
                                        <p className="student-review-request-note">
                                          Upgrade your subscription to access teacher-review requests.
                                        </p>
                                      </div>
                                    ) : requestCommentSubmission === attempt.submission_id ? (
                                      <form
                                        className="review-request-form"
                                        onSubmit={event => {
                                          event.preventDefault()
                                          void submitReviewRequest(attempt.submission_id)
                                        }}
                                      >
                                        <h3>Request Teacher Review</h3>
                                        <label>
                                          Task 1 comment <span>(optional)</span>
                                          <textarea
                                            maxLength={1000}
                                            rows={3}
                                            value={requestComments.task1}
                                            onChange={event => setRequestComments(current => ({
                                              ...current,
                                              task1: event.target.value,
                                            }))}
                                          />
                                        </label>
                                        <label>
                                          Task 2 comment <span>(optional)</span>
                                          <textarea
                                            maxLength={1000}
                                            rows={3}
                                            value={requestComments.task2}
                                            onChange={event => setRequestComments(current => ({
                                              ...current,
                                              task2: event.target.value,
                                            }))}
                                          />
                                        </label>
                                        <div className="review-request-form-actions">
                                          <button
                                            type="submit"
                                            className="review-button"
                                            disabled={reviewActionLoadingId === attempt.submission_id}
                                          >
                                            {reviewActionLoadingId === attempt.submission_id
                                              ? 'Submitting...'
                                              : 'Submit Review Request'}
                                          </button>
                                          <button
                                            type="button"
                                            className="review-request-cancel-button"
                                            onClick={() => {
                                              setRequestCommentSubmission(null)
                                              setRequestComments({ task1: '', task2: '' })
                                            }}
                                          >
                                            Cancel
                                          </button>
                                        </div>
                                      </form>
                                    ) : (
                                      <div>
                                        <button
                                          type="button"
                                          disabled={!canRequestReview}
                                          onClick={() => {
                                            setRequestComments({ task1: '', task2: '' })
                                            setRequestCommentSubmission(attempt.submission_id)
                                          }}
                                          className={`review-button${canRequestReview ? '' : ' is-disabled'}`}
                                          title={
                                            canRequestReview
                                              ? 'Request a teacher review'
                                              : 'Teacher review is available after AI grading has finished.'
                                          }
                                        >
                                          Request Teacher Review
                                        </button>
                                        {!canRequestReview && (
                                          <p className="student-review-request-note">
                                            {isFreePlan
                                              ? 'Upgrade your subscription to access teacher-review requests.'
                                              : isLoadingSubscription || !currentPlan
                                                ? 'Checking your subscription before enabling teacher-review requests.'
                                                : canViewFullFeedback
                                                  ? 'Teacher review can be requested once AI grading has finished.'
                                                  : 'Upgrade your subscription to access teacher-review requests.'}
                                          </p>
                                        )}
                                      </div>
                                    )}
                                  </div>
                                )}
                                {reviewActionError?.id === attempt.submission_id && (
                                  <p className="student-review-request-error" role="alert">
                                    {reviewActionError.message}
                                  </p>
                                )}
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
        <ScoreTrend
          points={visibleTrendPoints}
          showCriteria={canViewFullFeedback}
          freeTier={isFreePlan}
        />
      </div>
    </main>
  )
}

export default StudentDashboard
