import { Fragment, useCallback, useEffect, useMemo, useState } from 'react'
import { InteractionRequiredAuthError } from '@azure/msal-browser'
import { useMsal } from '@azure/msal-react'
import { useNavigate } from 'react-router-dom'
import WelcomeBanner from '../../components/WelcomeBanner'
import ScoreTrend, { type CriterionKey, type TrendAttempt } from '../../components/ScoreTrend'
import { tokenRequest } from '../../auth/msalConfig'

interface StudentDashboardProps {
  firstName: string
  userID: number
}

interface ApiErrorBody {
  detail?: string | { message?: string }
}

type ExamType = 'academic' | 'general' | null
type SubmissionGradingState =
  | 'pending'
  | 'failed'
  | 'ai_graded'
  | 'partially_reviewed'
  | 'human_reviewed'
type CriterionName =
  | 'task_response'
  | 'coherence_cohesion'
  | 'lexical_resource'
  | 'grammatical_range_accuracy'

// Summary response types used by the history table and score trend.
interface SummaryTask {
  response_id: number
  task_id: number
  task_type_id: number
  task_type_name: string
  task_number: number
  word_count: number
  grading_state: SubmissionGradingState
  overall_band: number | null
  criteria: Record<CriterionName, number> | null
}

interface SubmissionSummary {
  submission_id: number
  exam_type: ExamType
  started_at: string
  submitted_at: string | null
  grading_state: SubmissionGradingState
  overall_band: number | null
  task_1: SummaryTask
  task_2: SummaryTask
}

// Detail response types loaded when a submission is expanded.
interface Annotation {
  start_offset: number
  end_offset: number
  quoted_text: string
  feedback: string
}

interface CriterionResult {
  criterion: string
  name: string
  band: number
  comment: string | null
  annotations: Annotation[]
}

interface Reviewer {
  user_id: number
  first_name: string
  last_name: string
}

interface TaskResult {
  revision: number
  grader_type: string
  reviewed_by: Reviewer | null
  graded_at: string
  overall_band: number
  feedback_summary: string | null
  criteria: CriterionResult[]
}

interface SubmissionTaskDetail extends SummaryTask {
  instruction: string
  image_url: string | null
  min_words: number
  response_text: string
  result: TaskResult | null
}

interface SubmissionDetail extends Omit<SubmissionSummary, 'task_1' | 'task_2'> {
  task_1: SubmissionTaskDetail
  task_2: SubmissionTaskDetail
}

// Refined summary type for attempts with enough scores to chart.
type ScoredSubmissionSummary = SubmissionSummary & {
  exam_type: Exclude<ExamType, null>
  overall_band: number
  task_1: SummaryTask & { overall_band: number; criteria: Record<CriterionName, number> }
  task_2: SummaryTask & { overall_band: number; criteria: Record<CriterionName, number> }
}

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000'
const SUBMISSIONS_PATH = '/api/v1/student/me/submissions'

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

// The trend chart needs complete scores; pending submissions remain visible in the table only.
const hasTrendBands = (attempt: SubmissionSummary): attempt is ScoredSubmissionSummary =>
  attempt.exam_type !== null &&
  typeof attempt.overall_band === 'number' &&
  typeof attempt.task_1.overall_band === 'number' &&
  typeof attempt.task_2.overall_band === 'number' &&
  typeof attempt.task_1.criteria === 'object' &&
  attempt.task_1.criteria !== null &&
  typeof attempt.task_2.criteria === 'object' &&
  attempt.task_2.criteria !== null

const trendCriteria = (criteria: Record<CriterionName, number>): Record<CriterionKey, number> => ({
  taskResponse: criteria.task_response,
  coherenceCohesion: criteria.coherence_cohesion,
  lexicalResource: criteria.lexical_resource,
  grammaticalRange: criteria.grammatical_range_accuracy,
})

function StudentDashboard({ firstName, userID }: StudentDashboardProps) {
  const navigate = useNavigate()
  const { instance, accounts, inProgress } = useMsal()
  const accent = '#2563EB'
  const [expandedRow, setExpandedRow] = useState<number | null>(null)
  const [submissions, setSubmissions] = useState<SubmissionSummary[]>([])
  // Expanded results are cached by submission ID so reopening a row does not refetch its details.
  const [submissionDetails, setSubmissionDetails] = useState<Record<number, SubmissionDetail>>({})
  const [isLoadingSubmissions, setIsLoadingSubmissions] = useState(true)
  const [submissionError, setSubmissionError] = useState<string | null>(null)
  const [loadingDetailId, setLoadingDetailId] = useState<number | null>(null)
  const [detailError, setDetailError] = useState<{ id: number; message: string } | null>(null)
  const [listRetry, setListRetry] = useState(0)
  const [detailRetry, setDetailRetry] = useState(0)

  const requestApi = useCallback(
    async <T,>(path: string): Promise<T> => {
      // Reuse the signed-in account and acquire an API token for each protected request.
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
        throw new Error('Unable to get an access token for submissions. Please sign in again.', {
          cause: tokenError,
        })
      }

      const response = await fetch(`${API_BASE_URL}${path}`, {
        headers: {
          Accept: 'application/json',
          Authorization: `Bearer ${accessToken}`,
        },
      })
      if (!response.ok) {
        const body = (await response.json().catch(() => null)) as ApiErrorBody | null
        if (typeof body?.detail === 'string') throw new Error(body.detail)
        if (typeof body?.detail?.message === 'string') throw new Error(body.detail.message)
        throw new Error(`The request failed (${response.status}). Please try again.`)
      }
      return (await response.json()) as T
    },
    [accounts, instance],
  )

  useEffect(() => {
    if (inProgress !== 'none') return

    // Load lightweight summaries once authentication is settled; detail data loads on row expansion.
    let cancelled = false
    const loadSubmissions = async () => {
      setIsLoadingSubmissions(true)
      setSubmissionError(null)
      try {
        const result = await requestApi<SubmissionSummary[]>(SUBMISSIONS_PATH)
        if (!Array.isArray(result)) {
          throw new Error('The submissions API returned an unexpected response.')
        }
        if (!cancelled) setSubmissions(result)
      } catch (error) {
        if (!cancelled) {
          setSubmissionError(error instanceof Error ? error.message : 'Unable to load submissions.')
        }
      } finally {
        if (!cancelled) setIsLoadingSubmissions(false)
      }
    }

    void loadSubmissions()
    return () => {
      cancelled = true
    }
  }, [inProgress, listRetry, requestApi])

  useEffect(() => {
    if (expandedRow === null || submissionDetails[expandedRow]) return

    // Cancel updates for collapsed/switched rows and fetch only the currently expanded submission.
    let cancelled = false
    const submissionId = expandedRow
    const loadSubmissionDetail = async () => {
      setLoadingDetailId(submissionId)
      setDetailError(null)
      try {
        const detail = await requestApi<SubmissionDetail>(`${SUBMISSIONS_PATH}/${submissionId}`)
        if (!cancelled) {
          setSubmissionDetails(current => ({ ...current, [submissionId]: detail }))
        }
      } catch (error) {
        if (!cancelled) {
          setDetailError({
            id: submissionId,
            message: error instanceof Error ? error.message : 'Unable to load submission details.',
          })
        }
      } finally {
        if (!cancelled) setLoadingDetailId(null)
      }
    }

    void loadSubmissionDetail()
    return () => {
      cancelled = true
    }
  }, [detailRetry, expandedRow, requestApi, submissionDetails])

  const sortedAttempts = useMemo(
    () => [...submissions].sort((a, b) => b.started_at.localeCompare(a.started_at)),
    [submissions],
  )

  const trendPoints: TrendAttempt[] = useMemo(
    () =>
      sortedAttempts
        .filter(hasTrendBands)
        .map(attempt => ({
          id: String(attempt.submission_id),
          // ScoreTrend expects a date-only value, while the API returns ISO timestamps.
          date: (attempt.submitted_at ?? attempt.started_at).slice(0, 10),
          examType: attempt.exam_type === 'academic' ? 'Academic' : 'General',
          overallScore: attempt.overall_band,
          task1: {
            score: attempt.task_1.overall_band,
            criteria: trendCriteria(attempt.task_1.criteria),
          },
          task2: {
            score: attempt.task_2.overall_band,
            criteria: trendCriteria(attempt.task_2.criteria),
          },
        })),
    [sortedAttempts],
  )

  const toggleAttemptRow = (rowId: number) => {
    setExpandedRow(current => current === rowId ? null : rowId)
  }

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
                  {['Date', 'ID', 'Type', 'Task 1', 'Task 2', 'Overall', 'Status'].map(heading => (
                    <th key={heading} scope="col">{heading}</th>
                  ))}
                  <th scope="col" aria-label="Expand attempt" />
                </tr>
              </thead>
              <tbody>
                {/* Show loading, API errors, and empty history as distinct table states. */}
                {isLoadingSubmissions && (
                  <tr>
                    <td className="attempt-empty-state" colSpan={8} role="status">
                      Loading submissions...
                    </td>
                  </tr>
                )}
                {!isLoadingSubmissions && submissionError && (
                  <tr>
                    <td className="attempt-empty-state" colSpan={8}>
                      <p role="alert">{submissionError}</p>
                      <button type="button" onClick={() => setListRetry(value => value + 1)}>
                        Retry
                      </button>
                    </td>
                  </tr>
                )}
                {!isLoadingSubmissions && !submissionError && sortedAttempts.length === 0 && (
                  <tr>
                    <td className="attempt-empty-state" colSpan={8}>
                      No historic submissions available.
                    </td>
                  </tr>
                )}
                {!isLoadingSubmissions && !submissionError && sortedAttempts.map((attempt, index) => {
                  const isExpanded = expandedRow === attempt.submission_id
                  const detailsId = `${attempt.submission_id}-details`
                  const isLast = index === sortedAttempts.length - 1
                  const status = gradingStatus(attempt.grading_state)
                  const detail = submissionDetails[attempt.submission_id]
                  const tasks = detail
                    ? [detail.task_1, detail.task_2]
                    : []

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
                        <td>{attempt.submission_id}</td>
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
                          <td colSpan={8}>
                            {/* The detail response includes each task's writing and latest grading result. */}
                            {loadingDetailId === attempt.submission_id && (
                              <p role="status">Loading submission details...</p>
                            )}
                            {detailError?.id === attempt.submission_id && (
                              <div role="alert">
                                <p>{detailError.message}</p>
                                <button type="button" onClick={() => setDetailRetry(value => value + 1)}>
                                  Retry
                                </button>
                              </div>
                            )}
                            {detail && (
                              <>
                                <div className="attempt-detail-content">
                                  {tasks.map(task => (
                                    <section
                                      key={task.response_id}
                                      className="attempt-task-details"
                                    >
                                      <div className="attempt-task-heading">
                                        <h3>{task.task_type_name || `Task ${task.task_number}`}</h3>
                                        <span>
                                          Score:{' '}
                                          <strong className={`band-score ${typeof task.overall_band === 'number' ? bandScoreClass(task.overall_band) : ''}`}>
                                            {formatBand(task.overall_band)}
                                          </strong>
                                        </span>
                                      </div>
                                      <div className="attempt-task-writing-panel">
                                        <div>
                                          <h4>Prompt</h4>
                                          <p>{task.instruction}</p>
                                          {task.image_url && (
                                            <img
                                              className="attempt-task-image"
                                              src={task.image_url}
                                              alt={`${task.task_type_name} prompt`}
                                            />
                                          )}
                                        </div>
                                        <div className="attempt-task-writing-response">
                                          <h4>Your response · {task.word_count} words (minimum {task.min_words})</h4>
                                          <p>{task.response_text}</p>
                                        </div>
                                      </div>
                                      {task.result && (
                                        <section
                                          className="attempt-task-result"
                                        >
                                          <div className="attempt-task-result-heading">
                                            <h4>Results · Revision {task.result.revision}</h4>
                                            <span className={`band-score ${bandScoreClass(task.result.overall_band)}`}>
                                              Band {task.result.overall_band.toFixed(1)}
                                            </span>
                                          </div>
                                          <p className="attempt-task-result-meta">
                                            {formatLabel(task.result.grader_type)}
                                            {task.result.reviewed_by && ` · Reviewed by ${task.result.reviewed_by.first_name} ${task.result.reviewed_by.last_name}`}
                                            {` · Graded ${formatDate(task.result.graded_at)}`}
                                          </p>
                                          {task.result.feedback_summary && (
                                            <p className="attempt-task-result-feedback">{task.result.feedback_summary}</p>
                                          )}
                                          <div className="attempt-task-criteria-panel">
                                            <h4>Criteria and feedback</h4>
                                            <ul className="attempt-task-criteria">
                                              {task.result.criteria.map(criterion => (
                                                <li key={criterion.criterion}>
                                                  <div className="attempt-criterion-heading">
                                                    <strong>{criterion.name || formatLabel(criterion.criterion)}</strong>
                                                    <span className={`band-score ${bandScoreClass(criterion.band)}`}>
                                                      {criterion.band.toFixed(1)}
                                                    </span>
                                                  </div>
                                                  {criterion.comment && <p>{criterion.comment}</p>}
                                                  {criterion.annotations.map((annotation, annotationIndex) => (
                                                    <blockquote
                                                      className="attempt-criterion-annotation"
                                                      key={`${annotation.start_offset}-${annotation.end_offset}-${annotationIndex}`}
                                                    >
                                                      <p>“{annotation.quoted_text}”</p>
                                                      <footer>{annotation.feedback}</footer>
                                                    </blockquote>
                                                  ))}
                                                </li>
                                              ))}
                                            </ul>
                                          </div>
                                        </section>
                                      )}
                                      {!task.result && (
                                        <p role="status">Grading results are not available yet.</p>
                                      )}
                                    </section>
                                  ))}
                                </div>
                                <div className="review-button-container">
                                  <button
                                    onClick={event => {
                                      event.stopPropagation()
                                      requestReview()
                                    }}
                                    className="review-button"
                                  >
                                    Request Teacher Review
                                  </button>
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
