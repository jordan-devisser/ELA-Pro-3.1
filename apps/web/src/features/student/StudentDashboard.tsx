import { Fragment, useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useStudentSubscriptions } from '../../components/Subscription'
import WelcomeBanner from '../../components/WelcomeBanner'
import ScoreTrend from '../../components/ScoreTrend'
import SubmissionDetail from '../../components/SubmissionDetail'
import { exportCsv } from '../../components/exportCsv'
import toastService from '../../services/toastService'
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

const formatCurrency = (amount: number) =>
  new Intl.NumberFormat('en-AU', {
      style: 'currency',
      currency: 'AUD',
  }).format(amount)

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
  const [isExportingSubmissions, setIsExportingSubmissions] = useState(false)
  const [submissionExportError, setSubmissionExportError] = useState<string | null>(null)
  const [submissionPage, setSubmissionPage] = useState(1)
  const [submissionsPerPage, setSubmissionsPerPage] = useState(10)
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
    loadReviewRequests,
    loadSubmissionDetails,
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
  const canViewFullFeedback = currentPlan?.detailed_feedback ?? false
  const isFreePlan = currentPlan?.name.toLowerCase() === 'free'
  const visibleAttempts = useMemo(() => {
    if (!currentPlan) return []
    let attempts = sortedAttempts
    if (currentPlan.submission_history_months !== null) {
      const historyStart = new Date()
      historyStart.setMonth(historyStart.getMonth() - currentPlan.submission_history_months)
      attempts = attempts.filter(attempt => {
        const submissionDate = new Date(attempt.submitted_at ?? attempt.started_at)
        return submissionDate >= historyStart
      })
    }
    if (currentPlan.submission_history_limit !== null) {
      attempts = attempts.slice(0, currentPlan.submission_history_limit)
    }
    return attempts
  }, [currentPlan, sortedAttempts])
  const submissionPageCount = Math.max(1, Math.ceil(visibleAttempts.length / submissionsPerPage))
  const currentSubmissionPage = Math.min(submissionPage, submissionPageCount)
  const pageAttempts = visibleAttempts.slice(
    (currentSubmissionPage - 1) * submissionsPerPage,
    currentSubmissionPage * submissionsPerPage,
  )
  const visibleSubmissionIds = useMemo(
    () => new Set(visibleAttempts.map(attempt => attempt.submission_id)),
    [visibleAttempts],
  )
  const exportSubmissions = async () => {
    setIsExportingSubmissions(true)
    setSubmissionExportError(null)
    try {
      const details = await loadSubmissionDetails(visibleAttempts.map(attempt => attempt.submission_id))
      const headers = [
        'Date', 'Type', 'Overall Band', 'Status', 'Review Status',
        'Task 1 Type', 'Task 1 Prompt', 'Task 1 Response',
        'Task 1 Word Count', 'Task 1 Band', 'Task 1 Grading State',
        'Task 1 Feedback Summary', 'Task 1 Grader', 'Task 1 Graded At',
        ...(canViewFullFeedback ? ['Task 1 Criteria', 'Task 1 Student Comment'] : []),
        'Task 2 Type', 'Task 2 Prompt', 'Task 2 Response',
        'Task 2 Word Count', 'Task 2 Band', 'Task 2 Grading State',
        'Task 2 Feedback Summary', 'Task 2 Grader', 'Task 2 Graded At',
        ...(canViewFullFeedback ? ['Task 2 Criteria', 'Task 2 Student Comment'] : []),
      ]
      const rows = details.map(detail => {
        const formatGrader = (task: typeof detail.task_1) => task.result
          ? [
              task.result.grader_type === 'human' ? 'Teacher' : task.result.grader_type,
              task.result.reviewed_by
                ? `${task.result.reviewed_by.first_name} ${task.result.reviewed_by.last_name}`.trim()
                : null,
            ].filter(Boolean).join(' · ')
          : ''
        const formatCriteria = (task: typeof detail.task_1) => canViewFullFeedback
          ? task.result?.criteria.map(criterion => [
              `${criterion.name || criterion.criterion}: ${criterion.band.toFixed(1)}`,
              criterion.comment,
            ].filter(Boolean).join('\n')).join('\n\n') ?? ''
          : ''
        const review = detail.review_request
        return [
          formatDate(detail.submitted_at ?? detail.started_at),
          detail.exam_type ? formatLabel(detail.exam_type) : '—',
          formatBand(detail.overall_band),
          gradingStatus(detail.grading_state).label,
          review?.status ?? '',
          detail.task_1.task_type_name,
          detail.task_1.instruction,
          detail.task_1.response_text,
          detail.task_1.word_count,
          formatBand(detail.task_1.overall_band),
          detail.task_1.grading_state,
          detail.task_1.result?.feedback_summary ?? '',
          formatGrader(detail.task_1),
          detail.task_1.result ? formatDate(detail.task_1.result.graded_at) : '',
          ...(canViewFullFeedback
            ? [formatCriteria(detail.task_1), review?.task_1.student_comment ?? '']
            : []),
          detail.task_2.task_type_name,
          detail.task_2.instruction,
          detail.task_2.response_text,
          detail.task_2.word_count,
          formatBand(detail.task_2.overall_band),
          detail.task_2.grading_state,
          detail.task_2.result?.feedback_summary ?? '',
          formatGrader(detail.task_2),
          detail.task_2.result ? formatDate(detail.task_2.result.graded_at) : '',
          ...(canViewFullFeedback
            ? [formatCriteria(detail.task_2), review?.task_2.student_comment ?? '']
            : []),
        ]
      })
      exportCsv(`student-submissions-${new Date().toISOString().slice(0, 10)}.csv`, headers, rows)
      toastService.success('Submission history exported as CSV.')
    } catch (error) {
      setSubmissionExportError(
        error instanceof Error ? `Unable to export submissions: ${error.message}` : 'Unable to export submissions.',
      )
    } finally {
      setIsExportingSubmissions(false)
    }
  }
  const visibleTrendPoints = useMemo(
    () => trendPoints.filter(point => visibleSubmissionIds.has(Number(point.id))),
    [trendPoints, visibleSubmissionIds],
  )
  const reviewPeriod = useMemo(() => ({
    start: currentSubscription ? new Date(currentSubscription.start_date) : null,
    end: currentSubscription?.expires_at ? new Date(currentSubscription.expires_at) : null,
  }), [currentSubscription])
  const reviewPeriodSubmissionIds = useMemo(() => {
    const { start, end } = reviewPeriod
    if (!start || !end) return []
    return sortedAttempts
      .filter(attempt => {
        if (!attempt.submitted_at) return false
        const submittedAt = new Date(attempt.submitted_at)
        return submittedAt >= start && submittedAt < end
      })
      .map(attempt => attempt.submission_id)
  }, [reviewPeriod, sortedAttempts])
  const [reviewUsageRefresh, setReviewUsageRefresh] = useState(0)
  const reviewUsageKey = `${currentSubscription?.id ?? ''}:${reviewPeriodSubmissionIds.join(',')}:${reviewUsageRefresh}`
  const [reviewUsageState, setReviewUsageState] = useState<{
    key: string
    requests: { requested_at: string }[]
    error: string | null
  }>({ key: '', requests: [], error: null })
  useEffect(() => {
    if (isLoadingSubmissions || isLoadingSubscription || submissionError || subscriptionError) return
    if (currentPlan?.reviews_per_month === 0 || currentPlan?.reviews_per_month === null) return

    let active = true
    void loadReviewRequests(reviewPeriodSubmissionIds)
      .then(requests => {
        if (active) {
          setReviewUsageState({
            key: reviewUsageKey,
            requests,
            error: null,
          })
        }
      })
      .catch(error => {
        if (active) {
          setReviewUsageState({
            key: reviewUsageKey,
            requests: [],
            error: error instanceof Error ? error.message : 'Unable to check monthly review usage.',
          })
        }
      })
    return () => {
      active = false
    }
  }, [
    isLoadingSubmissions,
    isLoadingSubscription,
    currentPlan,
    loadReviewRequests,
    reviewPeriodSubmissionIds,
    reviewUsageKey,
    submissionError,
    subscriptionError,
  ])
  const reviewUsageIsLoading = reviewUsageState.key !== reviewUsageKey
  const reviewUsageError = reviewUsageIsLoading ? null : reviewUsageState.error
  const includedReviewsUsed = reviewUsageIsLoading || reviewUsageError
    ? null
    : reviewUsageState.requests.filter(request => {
      const requestedAt = new Date(request.requested_at)
      return reviewPeriod.start !== null
        && reviewPeriod.end !== null
        && requestedAt >= reviewPeriod.start
        && requestedAt < reviewPeriod.end
    }).length
  const includedReviewsRemaining = currentPlan?.reviews_per_month === null
    ? null
    : currentPlan?.reviews_per_month === 0
      ? 0
      : currentPlan && includedReviewsUsed !== null
        ? Math.max(0, currentPlan.reviews_per_month - includedReviewsUsed)
        : null
  const reviewQuotaIsKnown = currentPlan?.reviews_per_month === 0
    || currentPlan?.reviews_per_month === null
    || (!reviewUsageIsLoading && !reviewUsageError)
  const [pendingExtraReviewSubmission, setPendingExtraReviewSubmission] = useState<number | null>(null)
  const [extraReviewCredits, setExtraReviewCredits] = useState(0)
  const submissionStats = useMemo(() => {
    const now = new Date()
    const periodStart = currentSubscription
      ? new Date(currentSubscription.start_date)
      : new Date(now.getFullYear(), now.getMonth(), 1)
    const periodEnd = currentSubscription?.expires_at
      ? new Date(currentSubscription.expires_at)
      : new Date(now.getFullYear(), now.getMonth() + 1, 1)
    const monthlySubmissions = sortedAttempts.filter(attempt => {
      if (!attempt.submitted_at) return false
      const submittedAt = new Date(attempt.submitted_at)
      return submittedAt >= periodStart && submittedAt < periodEnd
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
      periodEnd,
    }
  }, [currentSubscription, sortedAttempts])
  const isCheckingSubmissionAllowance = isLoadingSubmissions || isLoadingSubscription
  const isSubmissionAllowanceUnavailable = Boolean(submissionError || subscriptionError)
    || (!isCheckingSubmissionAllowance && (!currentSubscription || !currentPlan))
  const hasNoRemainingSubmissions = !isCheckingSubmissionAllowance
    && !isSubmissionAllowanceUnavailable
    && currentPlan !== undefined
    && currentPlan.submissions_per_month !== null
    && submissionStats.monthlySubmissions >= currentPlan.submissions_per_month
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

  const confirmExtraReview = () => {
    if (pendingExtraReviewSubmission === null || currentPlan?.extra_review_price == null) return
    setExtraReviewCredits(credits => credits + 1)
    setRequestComments({ task1: '', task2: '' })
    setRequestCommentSubmission(pendingExtraReviewSubmission)
    setPendingExtraReviewSubmission(null)
  }

  const submitReviewRequest = async (submissionId: number) => {
    const usesExtraReview = includedReviewsRemaining === 0
    if (usesExtraReview && extraReviewCredits === 0) return
    const requested = await requestTeacherReview(
      submissionId,
      requestComments.task1,
      requestComments.task2,
    )
    if (requested) {
      if (usesExtraReview) setExtraReviewCredits(credits => Math.max(0, credits - 1))
      setReviewUsageRefresh(refresh => refresh + 1)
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
          submissionLimit: currentPlan?.submissions_per_month ?? null,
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
          type="button"
          className="export-csv-button"
          onClick={() => void exportSubmissions()}
          disabled={visibleAttempts.length === 0 || isLoadingSubmissions || isLoadingSubscription || isExportingSubmissions}
        >
          {isExportingSubmissions ? 'Preparing CSV…' : 'Export CSV'}
        </button>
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
      {submissionExportError && <p className="current-exam-message" role="alert">{submissionExportError}</p>}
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
                  && !submissionError && !subscriptionError && pageAttempts.map((attempt, index) => {
                  const isExpanded = expandedRow === attempt.submission_id
                  const detailsId = `${attempt.submission_id}-details`
                  const isLast = index === pageAttempts.length - 1
                  const status = gradingStatus(attempt.grading_state)
                  const detail = submissionDetails[attempt.submission_id]
                  const reviewRequest = detail?.review_request
                  const reviewIsEligible = canViewFullFeedback
                    && detail !== undefined
                    && !reviewRequest
                    && detail.task_1.grading_state !== 'pending'
                    && detail.task_2.grading_state !== 'pending'
                  const canRequestReview = reviewIsEligible
                    && reviewQuotaIsKnown
                    && (
                      includedReviewsRemaining === null
                      || includedReviewsRemaining > 0
                      || extraReviewCredits > 0
                    )
                  const canPurchaseExtraReview = reviewIsEligible
                    && currentPlan?.extra_review_price !== null
                    && currentPlan?.extra_review_price !== undefined
                    && (
                      currentPlan.reviews_per_month === 0
                      || (
                        includedReviewsRemaining === 0
                        && !reviewUsageIsLoading
                        && !reviewUsageError
                      )
                    )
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
                                        {canPurchaseExtraReview && (
                                          <button
                                            type="button"
                                            className="review-button review-button--purchase"
                                            title={`An extra teacher review is available. Price: ${formatCurrency(Number(currentPlan.extra_review_price))}.`}
                                            onClick={() => setPendingExtraReviewSubmission(attempt.submission_id)}
                                          >
                                            Continue with extra review · {formatCurrency(Number(currentPlan.extra_review_price))}
                                          </button>
                                        )}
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
                                              : reviewUsageError
                                                ? 'Unable to verify your included teacher-review usage.'
                                                : reviewUsageIsLoading
                                                  && currentPlan?.reviews_per_month !== 0
                                                    ? 'Checking included teacher-review usage.'
                                                  : includedReviewsRemaining === 0
                                                    ? 'No included reviews remain. Continue with an extra review at the displayed price.'
                                              : 'Teacher review is available after AI grading has finished.'
                                          }
                                        >
                                          Request Teacher Review
                                        </button>
                                        {!canRequestReview && (
                                          <p className="student-review-request-note">
                                            {isFreePlan
                                              ? 'Upgrade your subscription to access teacher-review requests.'
                                              : reviewUsageError
                                                ? `Unable to verify teacher-review usage: ${reviewUsageError}`
                                                : reviewUsageIsLoading && currentPlan?.reviews_per_month !== 0
                                                  ? 'Checking your included teacher-review allowance...'
                                                  : includedReviewsRemaining === 0
                                                    ? `No included teacher reviews remain. ${canPurchaseExtraReview ? 'Use the extra-review option above to continue.' : 'An extra review is not available for this plan.'}`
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
          {!isLoadingSubmissions && !isLoadingSubscription
            && !submissionError && !subscriptionError && visibleAttempts.length > 0 && (
            <nav className="submission-pagination" aria-label="Submission pages">
              <label>
                Submissions per page
                <select
                  value={submissionsPerPage}
                  onChange={event => {
                    setSubmissionsPerPage(Number(event.target.value))
                    setSubmissionPage(1)
                  }}
                >
                  {[10, 25, 50, 100].map(size => <option key={size} value={size}>{size}</option>)}
                </select>
              </label>
              <div className="submission-pagination-controls">
                <span>
                  Showing {(currentSubmissionPage - 1) * submissionsPerPage + 1}–
                  {Math.min(currentSubmissionPage * submissionsPerPage, visibleAttempts.length)}
                  {' '}of {visibleAttempts.length}
                </span>
                <button
                  type="button"
                  onClick={() => setSubmissionPage(currentSubmissionPage - 1)}
                  disabled={currentSubmissionPage <= 1}
                >
                  Previous
                </button>
                <span>Page {currentSubmissionPage} of {submissionPageCount}</span>
                <button
                  type="button"
                  onClick={() => setSubmissionPage(currentSubmissionPage + 1)}
                  disabled={currentSubmissionPage >= submissionPageCount}
                >
                  Next
                </button>
              </div>
            </nav>
          )}
        </div>
      </div>

      <div className="score-trend-card">
        <ScoreTrend
          points={visibleTrendPoints}
          showCriteria={canViewFullFeedback}
          freeTier={isFreePlan}
        />
      </div>
      {pendingExtraReviewSubmission !== null && currentPlan?.extra_review_price != null && (
        <div
          className="current-exam-dialog-backdrop"
          onMouseDown={event => {
            if (event.target === event.currentTarget) setPendingExtraReviewSubmission(null)
          }}
        >
          <section
            className="current-exam-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="extra-review-confirmation-title"
          >
            <h2 id="extra-review-confirmation-title">Continue with an extra teacher review?</h2>
            <p>
              The extra-review price is {formatCurrency(Number(currentPlan.extra_review_price))}.
            </p>
            <p>
              Continuing opens the teacher-review request form. This frontend workflow does not charge you or record a purchase.
            </p>
            <div className="current-exam-dialog-actions">
              <button
                type="button"
                className="current-exam-dialog-cancel"
                onClick={() => setPendingExtraReviewSubmission(null)}
              >
                Go back
              </button>
              <button
                type="button"
                className="review-button"
                onClick={confirmExtraReview}
              >
                Continue to request form
              </button>
            </div>
          </section>
        </div>
      )}
    </main>
  )
}

export default StudentDashboard
