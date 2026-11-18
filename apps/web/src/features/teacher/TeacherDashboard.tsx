import { Fragment, useCallback, useEffect, useMemo, useState } from 'react'
import { InteractionRequiredAuthError } from '@azure/msal-browser'
import { useMsal } from '@azure/msal-react'
import { tokenRequest } from '../../auth/msalConfig'
import WelcomeBanner from '../../components/WelcomeBanner'
import SubmissionDetail from '../../components/SubmissionDetail'
import { exportCsv } from '../../components/exportCsv'
import toastService from '../../services/toastService'
import type {
  CriterionResult,
  SubmissionDetail as SubmissionDetailData,
  SubmissionGradingState,
  SubmissionSummary,
  SubmissionTaskDetail,
} from '../student/useSubmissionHistory'
import './TeacherDashboard.css'

type TeacherTab = 'submissions' | 'students' | 'metrics'
type ReviewRequestStatus = 'pending' | 'completed'
type StudentSortKey = 'name' | 'submissions' | 'averageBand' | 'trend'
type CriterionKey =
  | 'task_response'
  | 'coherence_cohesion'
  | 'lexical_resource'
  | 'grammatical_range_accuracy'

interface TeacherUser {
  user_id: number
  first_name: string
  last_name: string
  email: string
}

interface AvailableTeacher extends TeacherUser {
  pending_review_requests: number
}

interface TeacherSubmission extends Omit<SubmissionSummary, 'submitted_at'> {
  submitted_at: string
  student: TeacherUser
  review_request_status: ReviewRequestStatus | null
}

interface TeacherReviewRequestTask {
  request_id: number
  response_id: number
  task_number: 1 | 2
  task_type_name: string
  status: ReviewRequestStatus
  student_comment: string | null
  assigned_to: TeacherUser
  closed_at: string | null
  result_id: number | null
}

interface TeacherReviewRequest {
  submission_id: number
  student: TeacherUser
  exam_type: 'academic' | 'general' | null
  submitted_at: string
  requested_at: string
  status: ReviewRequestStatus
  assigned_to: TeacherUser | null
  task_1: TeacherReviewRequestTask
  task_2: TeacherReviewRequestTask
}

interface TeacherSubmissionDetail extends SubmissionDetailData {
  student: TeacherUser
  review_request: TeacherReviewRequest | null
}

interface CriterionDraft {
  band: string
  comment: string
  annotations: { quote: string; feedback: string }[]
}

interface ReviewDraft {
  feedback_summary: string
  criteria: Record<CriterionKey, CriterionDraft>
}

interface TeacherReviewCriterionPayload {
  band: number
  comment: string
  annotations: { quote: string; feedback: string }[]
}

interface TeacherReviewPayload {
  feedback_summary: string
  criteria: Record<CriterionKey, TeacherReviewCriterionPayload>
}

interface ApiErrorBody {
  detail?: string | {
    code?: string
    message?: string
    quotes?: string[]
  }
}

interface TeacherDashboardProps {
  firstName: string
  userID: number
}

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000'
const TEACHER_API = '/api/v1/teacher'
const PAGE_SIZE = 200
const CRITERIA: { key: CriterionKey; label: string }[] = [
  { key: 'task_response', label: 'Task Achievement / Response' },
  { key: 'coherence_cohesion', label: 'Coherence and Cohesion' },
  { key: 'lexical_resource', label: 'Lexical Resource' },
  { key: 'grammatical_range_accuracy', label: 'Grammatical Range and Accuracy' },
]

const fullName = (user: Pick<TeacherUser, 'first_name' | 'last_name'>) =>
  `${user.first_name} ${user.last_name}`.trim()

const formatDate = (date: string) => new Date(date).toLocaleDateString('en-AU', {
  day: 'numeric',
  month: 'short',
  year: 'numeric',
})

const formatBand = (score: number | null) =>
  typeof score === 'number' ? score.toFixed(1) : '—'

const scoreClass = (score: number | null) =>
  score === null
    ? ''
    : score >= 7.5
      ? 'band-score--excellent'
      : score >= 6
        ? 'band-score--developing'
        : 'band-score--needs-work'

const teacherScoreClass = (score: number) =>
  score >= 7.5 ? 'teacher-score--high' : score >= 6 ? 'teacher-score--mid' : 'teacher-score--low'

const statusDetails = (submission: TeacherSubmission) => {
  if (submission.review_request_status === 'pending') {
    return {
      label: submission.grading_state === 'partially_reviewed'
        ? 'Review in Progress'
        : 'Review Requested',
      className: 'submission-status--pending',
    }
  }
  if (submission.review_request_status === 'completed') {
    return { label: 'Teacher Feedback', className: 'submission-status--feedback' }
  }

  const labels: Record<SubmissionGradingState, { label: string; className: string }> = {
    pending: { label: 'Pending', className: 'submission-status--pending' },
    failed: { label: 'Grading Failed', className: 'submission-status--failed' },
    ai_graded: { label: 'AI Feedback', className: 'submission-status--feedback' },
    partially_reviewed: { label: 'Review in Progress', className: 'submission-status--pending' },
    human_reviewed: { label: 'Teacher Feedback', className: 'submission-status--feedback' },
  }
  return labels[submission.grading_state]
}

function createReviewDraft(task: SubmissionTaskDetail): ReviewDraft {
  const existing = new Map<string, CriterionResult>(
    task.result?.criteria.map(criterion => [criterion.criterion, criterion]) ?? [],
  )

  return {
    feedback_summary: task.result?.feedback_summary ?? '',
    criteria: Object.fromEntries(CRITERIA.map(({ key }) => {
      const criterion = existing.get(key)
      return [key, {
        band: criterion ? String(criterion.band) : '',
        comment: criterion?.comment ?? '',
        annotations: criterion?.annotations.map(({ quoted_text, feedback }) => ({
          quote: quoted_text,
          feedback,
        })) ?? [],
      }]
    })) as Record<CriterionKey, CriterionDraft>,
  }
}

function errorMessage(body: ApiErrorBody | null, status: number) {
  const detail = body?.detail
  if (typeof detail === 'string') return detail
  if (detail?.message) {
    const quotes = detail.quotes?.length ? ` Unmatched quotes: ${detail.quotes.join(' | ')}` : ''
    return `${detail.message}${quotes}`
  }
  return `The request failed (${status}). Please try again.`
}

function TeacherDashboard({ firstName, userID }: TeacherDashboardProps) {
  const { instance, accounts, inProgress } = useMsal()
  const [activeTab, setActiveTab] = useState<TeacherTab>('submissions')
  const [studentFilter, setStudentFilter] = useState('all')
  const [statusFilter, setStatusFilter] = useState('all')
  const [expandedSubmission, setExpandedSubmission] = useState<number | null>(null)
  const [expandedStudent, setExpandedStudent] = useState<number | null>(null)
  const [studentSort, setStudentSort] = useState<{
    key: StudentSortKey
    direction: 'ascending' | 'descending'
  }>({ key: 'trend', direction: 'ascending' })
  const [submissions, setSubmissions] = useState<TeacherSubmission[]>([])
  const [reviewRequests, setReviewRequests] = useState<TeacherReviewRequest[]>([])
  const [myReviewRequests, setMyReviewRequests] = useState<TeacherReviewRequest[]>([])
  const [availableTeachers, setAvailableTeachers] = useState<AvailableTeacher[]>([])
  const [details, setDetails] = useState<Record<number, TeacherSubmissionDetail>>({})
  const [isExportingSubmissions, setIsExportingSubmissions] = useState(false)
  const [submissionExportError, setSubmissionExportError] = useState<string | null>(null)
  const [submissionPage, setSubmissionPage] = useState(1)
  const [submissionsPerPage, setSubmissionsPerPage] = useState(10)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [assignmentLoadError, setAssignmentLoadError] = useState<string | null>(null)
  const [loadingDetailId, setLoadingDetailId] = useState<number | null>(null)
  const [detailError, setDetailError] = useState<{ id: number; message: string } | null>(null)
  const [savingReview, setSavingReview] = useState<{ submissionId: number; taskNumber: 1 | 2 } | null>(null)
  const [reviewError, setReviewError] = useState<{ submissionId: number; taskNumber: 1 | 2; message: string } | null>(null)
  const [editingReview, setEditingReview] = useState<{ submissionId: number; taskNumber: 1 | 2 } | null>(null)
  const [reviewDraft, setReviewDraft] = useState<ReviewDraft | null>(null)
  const [editingAssignmentId, setEditingAssignmentId] = useState<number | null>(null)
  const [selectedTeacherId, setSelectedTeacherId] = useState<string | null>(null)
  const [reassigningId, setReassigningId] = useState<number | null>(null)
  const [reassignError, setReassignError] = useState<{ id: number; message: string } | null>(null)

  const requestApi = useCallback(
    async <T,>(path: string, init?: RequestInit): Promise<T> => {
      const account = instance.getActiveAccount() ?? accounts[0]
      if (!account) throw new Error('Your signed-in account could not be found. Please sign in again.')

      let accessToken: string
      try {
        const token = await instance.acquireTokenSilent({ ...tokenRequest, account })
        accessToken = token.accessToken
      } catch (tokenError) {
        if (tokenError instanceof InteractionRequiredAuthError) {
          void instance.acquireTokenRedirect({ ...tokenRequest, account })
        }
        throw new Error('Unable to get an access token for the teacher API. Please sign in again.', {
          cause: tokenError,
        })
      }

      const response = await fetch(`${API_BASE_URL}${path}`, {
        ...init,
        headers: {
          Accept: 'application/json',
          ...(init?.body ? { 'Content-Type': 'application/json' } : {}),
          ...init?.headers,
          Authorization: `Bearer ${accessToken}`,
        },
      })
      if (!response.ok) {
        const body = await response.json().catch(() => null) as ApiErrorBody | null
        throw new Error(errorMessage(body, response.status))
      }
      if (response.status === 204) return undefined as T
      return await response.json() as T
    },
    [accounts, instance],
  )

  const loadData = useCallback(async () => {
    setLoading(true)
    setLoadError(null)
    try {
      const allSubmissions: TeacherSubmission[] = []
      let offset = 0
      while (true) {
        const page = await requestApi<TeacherSubmission[]>(
          `${TEACHER_API}/submissions?limit=${PAGE_SIZE}&offset=${offset}`,
        )
        if (!Array.isArray(page)) throw new Error('The teacher submissions API returned an unexpected response.')
        allSubmissions.push(...page)
        if (page.length < PAGE_SIZE) break
        offset += PAGE_SIZE
      }

      const requests: TeacherReviewRequest[] = []
      offset = 0
      while (true) {
        const page = await requestApi<TeacherReviewRequest[]>(
          `${TEACHER_API}/review-requests?status=all&limit=${PAGE_SIZE}&offset=${offset}`,
        )
        if (!Array.isArray(page)) throw new Error('The review requests API returned an unexpected response.')
        requests.push(...page)
        if (page.length < PAGE_SIZE) break
        offset += PAGE_SIZE
      }
      const myRequests: TeacherReviewRequest[] = []
      offset = 0
      while (true) {
        const page = await requestApi<TeacherReviewRequest[]>(
          `${TEACHER_API}/review-requests?status=pending&assigned_to=${userID}&limit=${PAGE_SIZE}&offset=${offset}`,
        )
        if (!Array.isArray(page)) throw new Error('The assigned review requests API returned an unexpected response.')
        myRequests.push(...page)
        if (page.length < PAGE_SIZE) break
        offset += PAGE_SIZE
      }

      const availableTeachers = await requestApi<AvailableTeacher[]>(`${TEACHER_API}/teachers`)
      if (!Array.isArray(availableTeachers)) {
        throw new Error('The available teachers API returned an unexpected response.')
      }

      const requestSubmissionIds = new Set(requests.map(request => request.submission_id))
      const assignmentDetails: Record<number, TeacherSubmissionDetail> = {}
      const assignmentErrors: string[] = []
      const submissionsNeedingAssignmentDetails = allSubmissions.filter(submission => (
        !requestSubmissionIds.has(submission.submission_id)
        && ['Review in Progress', 'Teacher Feedback'].includes(statusDetails(submission).label)
      ))
      for (let index = 0; index < submissionsNeedingAssignmentDetails.length; index += 8) {
        const batch = submissionsNeedingAssignmentDetails.slice(index, index + 8)
        const results = await Promise.all(batch.map(async submission => {
          try {
            const detail = await requestApi<TeacherSubmissionDetail>(
              `${TEACHER_API}/submissions/${submission.submission_id}`,
            )
            return { submissionId: submission.submission_id, detail }
          } catch (error) {
            return {
              submissionId: submission.submission_id,
              error: error instanceof Error ? error.message : 'Unable to load review assignment.',
            }
          }
        }))
        for (const result of results) {
          if ('error' in result) {
            assignmentErrors.push(`Submission ${result.submissionId}: ${result.error}`)
          } else {
            assignmentDetails[result.submissionId] = result.detail
          }
        }
      }
      setSubmissions(allSubmissions)
      setReviewRequests(requests)
      setMyReviewRequests(myRequests)
      setAvailableTeachers(availableTeachers)
      setDetails(current => ({ ...current, ...assignmentDetails }))
      setAssignmentLoadError(assignmentErrors.length > 0
        ? `Some teacher assignments could not be loaded. ${assignmentErrors.join(' ')}`
        : null)
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : 'Unable to load teacher dashboard data.')
    } finally {
      setLoading(false)
    }
  }, [requestApi, userID])

  useEffect(() => {
    if (inProgress !== 'none') return
    const timer = window.setTimeout(() => void loadData(), 0)
    return () => window.clearTimeout(timer)
  }, [inProgress, loadData])

  const loadDetail = useCallback(async (submissionId: number, force = false) => {
    if (!force && details[submissionId]) return
    setLoadingDetailId(submissionId)
    setDetailError(null)
    try {
      const detail = await requestApi<TeacherSubmissionDetail>(
        `${TEACHER_API}/submissions/${submissionId}`,
      )
      setDetails(current => ({ ...current, [submissionId]: detail }))
    } catch (error) {
      setDetailError({
        id: submissionId,
        message: error instanceof Error ? error.message : 'Unable to load submission details.',
      })
    } finally {
      setLoadingDetailId(null)
    }
  }, [details, requestApi])

  const students = useMemo(() => {
    const grouped = new Map<number, TeacherSubmission[]>()
    for (const submission of submissions) {
      const group = grouped.get(submission.student.user_id) ?? []
      group.push(submission)
      grouped.set(submission.student.user_id, group)
    }
    return [...grouped.entries()].map(([id, attempts]) => {
      const scored = attempts.filter(attempt => typeof attempt.overall_band === 'number')
      const average = scored.length
        ? scored.reduce((sum, attempt) => sum + (attempt.overall_band ?? 0), 0) / scored.length
        : null
      const latestDate = attempts.reduce(
        (latest, attempt) => attempt.submitted_at > latest ? attempt.submitted_at : latest,
        attempts[0].submitted_at,
      )
      const orderedScores = [...scored].sort((a, b) => b.submitted_at.localeCompare(a.submitted_at))
      let trend = 'Not enough data'
      if (orderedScores.length >= 2) {
        const delta = (orderedScores[0].overall_band ?? 0) - (orderedScores[1].overall_band ?? 0)
        trend = delta > 0 ? 'Improving' : delta < 0 ? 'Declining' : 'Stable'
      }
      return {
        id,
        name: fullName(attempts[0].student),
        email: attempts[0].student.email,
        submissions: attempts.length,
        averageBand: average,
        lastActive: latestDate,
        trend,
        attempts,
      }
    }).sort((a, b) => a.name.localeCompare(b.name))
  }, [submissions])

  const sortedStudents = useMemo(() => {
    const trendOrder = ['Improving', 'Stable', 'Declining', 'Not enough data']
    const direction = studentSort.direction === 'ascending' ? 1 : -1
    return [...students].sort((a, b) => {
      let difference = 0
      if (studentSort.key === 'name') {
        difference = a.name.localeCompare(b.name)
      } else if (studentSort.key === 'submissions') {
        difference = a.submissions - b.submissions
      } else if (studentSort.key === 'averageBand') {
        if (a.averageBand === null || b.averageBand === null) {
          if (a.averageBand === null && b.averageBand !== null) return 1
          if (a.averageBand !== null && b.averageBand === null) return -1
        } else {
          difference = a.averageBand - b.averageBand
        }
      } else {
        difference = trendOrder.indexOf(a.trend) - trendOrder.indexOf(b.trend)
      }
      return difference * direction || a.name.localeCompare(b.name)
    })
  }, [studentSort, students])

  const sortStudentsBy = (key: StudentSortKey) => {
    setStudentSort(current => ({
      key,
      direction: current.key === key && current.direction === 'ascending'
        ? 'descending'
        : 'ascending',
    }))
  }

  const pendingReviews = reviewRequests.filter(request => request.status === 'pending').length
  const myPendingReviews = myReviewRequests.length
  const reviewsInProgress = submissions.filter(
    submission => statusDetails(submission).label === 'Review in Progress',
  ).length
  const myPendingSubmissionIds = useMemo(
    () => new Set(myReviewRequests.map(request => request.submission_id)),
    [myReviewRequests],
  )
  const averageBand = useMemo(() => {
    const scores = submissions.flatMap(submission => (
      typeof submission.overall_band === 'number' ? [submission.overall_band] : []
    ))
    return scores.length ? scores.reduce((sum, score) => sum + score, 0) / scores.length : null
  }, [submissions])

  const studentOptions = useMemo(
    () => [...new Map(submissions.map(submission => [
      submission.student.user_id,
      fullName(submission.student),
    ])).entries()],
    [submissions],
  )

  const filteredSubmissions = useMemo(() => submissions
    .filter(submission => {
      const matchesStudent = studentFilter === 'all'
        || submission.student.user_id === Number(studentFilter)
      const matchesStatus = statusFilter === 'all'
        || (statusFilter === 'my-pending' && myPendingSubmissionIds.has(submission.submission_id))
        || statusDetails(submission).label === statusFilter
      return matchesStudent && matchesStatus
    })
    .sort((a, b) => b.submitted_at.localeCompare(a.submitted_at)),
  [myPendingSubmissionIds, statusFilter, studentFilter, submissions])
  const submissionPageCount = Math.max(1, Math.ceil(filteredSubmissions.length / submissionsPerPage))
  const currentSubmissionPage = Math.min(submissionPage, submissionPageCount)
  const pageSubmissions = filteredSubmissions.slice(
    (currentSubmissionPage - 1) * submissionsPerPage,
    currentSubmissionPage * submissionsPerPage,
  )

  const exportSubmissions = async () => {
    setIsExportingSubmissions(true)
    setSubmissionExportError(null)
    try {
      const missingDetails = filteredSubmissions
        .filter(submission => !details[submission.submission_id])
      const loadedDetails: Record<number, TeacherSubmissionDetail> = { ...details }
      for (let index = 0; index < missingDetails.length; index += 8) {
        const batch = missingDetails.slice(index, index + 8)
        const results = await Promise.all(batch.map(submission =>
          requestApi<TeacherSubmissionDetail>(
            `${TEACHER_API}/submissions/${submission.submission_id}`,
          ),
        ))
        results.forEach(detail => {
          loadedDetails[detail.submission_id] = detail
        })
      }
      setDetails(current => ({ ...current, ...loadedDetails }))

      const headers = [
        'Date', 'Student', 'Exam Type', 'Overall Band', 'Submission Status',
        'Review Status',
        'Task 1 Type', 'Task 1 Prompt', 'Task 1 Prompt Image URL', 'Task 1 Response', 'Task 1 Word Count',
        'Task 1 Minimum Words', 'Task 1 Band', 'Task 1 Grading State',
        'Task 1 Feedback Summary', 'Task 1 Grader', 'Task 1 Graded At',
        'Task 1 Criteria and Annotations', 'Task 1 Assigned Teacher', 'Task 1 Student Comment',
        'Task 2 Type', 'Task 2 Prompt', 'Task 2 Prompt Image URL', 'Task 2 Response', 'Task 2 Word Count',
        'Task 2 Minimum Words', 'Task 2 Band', 'Task 2 Grading State',
        'Task 2 Feedback Summary', 'Task 2 Grader', 'Task 2 Graded At',
        'Task 2 Criteria and Annotations', 'Task 2 Assigned Teacher', 'Task 2 Student Comment',
      ]
      const formatCriteria = (task: SubmissionTaskDetail) => task.result?.criteria
        .map(criterion => [
          `${criterion.name || criterion.criterion}: ${criterion.band.toFixed(1)}`,
          criterion.comment,
          ...criterion.annotations.map(annotation => (
            `Quote: ${annotation.quoted_text} | Feedback: ${annotation.feedback}`
          )),
        ].filter(Boolean).join('\n'))
        .join('\n\n') ?? ''
      const formatGrader = (task: SubmissionTaskDetail) => task.result
        ? [
            task.result.grader_type === 'human' ? 'Teacher' : task.result.grader_type,
            task.result.reviewed_by ? fullName(task.result.reviewed_by) : null,
          ].filter(Boolean).join(' · ')
        : ''
      const rows = filteredSubmissions.map(submission => {
        const detail = loadedDetails[submission.submission_id]
        if (!detail) {
          throw new Error(`Details for submission ${submission.submission_id} were not returned.`)
        }
        const request = detail.review_request
        const reviewRequest = reviewRequests.find(item => item.submission_id === submission.submission_id)
          ?? request
        const task1Request = reviewRequest?.task_1
        const task2Request = reviewRequest?.task_2
        const assignedTeacher = (taskNumber: 1 | 2) => {
          const taskRequest = taskNumber === 1 ? task1Request : task2Request
          if (taskRequest) return fullName(taskRequest.assigned_to)
          const task = taskNumber === 1 ? detail.task_1 : detail.task_2
          return task.result?.reviewed_by ? fullName(task.result.reviewed_by) : ''
        }
        return [
          formatDate(submission.submitted_at),
          fullName(submission.student),
          submission.exam_type
            ? `${submission.exam_type[0].toUpperCase()}${submission.exam_type.slice(1)}`
            : '—',
          formatBand(submission.overall_band),
          statusDetails(submission).label,
          reviewRequest?.status ?? '',
          detail.task_1.task_type_name,
          detail.task_1.instruction,
          detail.task_1.image_url,
          detail.task_1.response_text,
          detail.task_1.word_count,
          detail.task_1.min_words,
          formatBand(detail.task_1.overall_band),
          detail.task_1.grading_state,
          detail.task_1.result?.feedback_summary ?? '',
          formatGrader(detail.task_1),
          detail.task_1.result ? formatDate(detail.task_1.result.graded_at) : '',
          formatCriteria(detail.task_1),
          assignedTeacher(1),
          task1Request?.student_comment ?? '',
          detail.task_2.task_type_name,
          detail.task_2.instruction,
          detail.task_2.image_url,
          detail.task_2.response_text,
          detail.task_2.word_count,
          detail.task_2.min_words,
          formatBand(detail.task_2.overall_band),
          detail.task_2.grading_state,
          detail.task_2.result?.feedback_summary ?? '',
          formatGrader(detail.task_2),
          detail.task_2.result ? formatDate(detail.task_2.result.graded_at) : '',
          formatCriteria(detail.task_2),
          assignedTeacher(2),
          task2Request?.student_comment ?? '',
        ]
      })
      exportCsv(`teacher-submissions-${new Date().toISOString().slice(0, 10)}.csv`, headers, rows)
      toastService.success('Submissions exported as CSV.')
    } catch (error) {
      setSubmissionExportError(
        error instanceof Error ? `Unable to export submissions: ${error.message}` : 'Unable to export submissions.',
      )
    } finally {
      setIsExportingSubmissions(false)
    }
  }

  const startReview = (submissionId: number, task: SubmissionTaskDetail) => {
    const taskNumber = task.task_number === 1 ? 1 : 2
    setEditingReview({ submissionId, taskNumber })
    setReviewDraft(createReviewDraft(task))
    setReviewError(null)
  }

  const updateCriterion = (
    key: CriterionKey,
    update: (criterion: CriterionDraft) => CriterionDraft,
  ) => {
    setReviewDraft(current => current
      ? { ...current, criteria: { ...current.criteria, [key]: update(current.criteria[key]) } }
      : current)
  }

  const saveReview = async () => {
    if (!editingReview || !reviewDraft) return
    const { submissionId, taskNumber } = editingReview
    const toPayload = (key: CriterionKey): TeacherReviewCriterionPayload => {
      const criterion = reviewDraft.criteria[key]
      return {
        band: Number(criterion.band),
        comment: criterion.comment.trim(),
        annotations: criterion.annotations.map(annotation => ({
          quote: annotation.quote.trim(),
          feedback: annotation.feedback.trim(),
        })),
      }
    }
    const reviewPayload: TeacherReviewPayload = {
      feedback_summary: reviewDraft.feedback_summary.trim(),
      criteria: {
        task_response: toPayload('task_response'),
        coherence_cohesion: toPayload('coherence_cohesion'),
        lexical_resource: toPayload('lexical_resource'),
        grammatical_range_accuracy: toPayload('grammatical_range_accuracy'),
      },
    }

    setSavingReview(editingReview)
    setReviewError(null)
    try {
      await requestApi(
        `${TEACHER_API}/review-requests/${submissionId}/tasks/${taskNumber}/review`,
        {
          method: 'POST',
          body: JSON.stringify(reviewPayload),
        },
      )
      toastService.success(`Task ${taskNumber} feedback submitted.`)
      setEditingReview(null)
      setReviewDraft(null)
      await Promise.all([loadData(), loadDetail(submissionId, true)])
    } catch (error) {
      setReviewError({
        submissionId,
        taskNumber,
        message: error instanceof Error ? error.message : 'Unable to save this review.',
      })
    } finally {
      setSavingReview(null)
    }
  }

  const reassignRequest = async (submissionId: number, selectedTeacherId: string) => {
    const teacherId = Number(selectedTeacherId)
    if (!Number.isInteger(teacherId) || teacherId < 1) {
      setReassignError({ id: submissionId, message: 'Enter a valid active teacher ID.' })
      return
    }
    setReassigningId(submissionId)
    setReassignError(null)
    try {
      await requestApi(
        `${TEACHER_API}/review-requests/${submissionId}/assignee`,
        { method: 'PATCH', body: JSON.stringify({ teacher_id: teacherId }) },
      )
      toastService.success('Teacher assignment updated.')
      await Promise.all([loadData(), loadDetail(submissionId, true)])
      setEditingAssignmentId(null)
      setSelectedTeacherId(null)
    } catch (error) {
      setReassignError({
        id: submissionId,
        message: error instanceof Error ? error.message : 'Unable to reassign this review request.',
      })
    } finally {
      setReassigningId(null)
    }
  }

  const bandCounts = useMemo(() => {
    const ranges = ['< 5', '5–5.9', '6–6.9', '7–7.9', '8+']
    const counts = [0, 0, 0, 0, 0]
    submissions.forEach(submission => {
      const band = submission.overall_band
      if (band === null) return
      const index = band < 5 ? 0 : band < 6 ? 1 : band < 7 ? 2 : band < 8 ? 3 : 4
      counts[index] += 1
    })
    return ranges.map((label, index) => ({ label, count: counts[index] }))
  }, [submissions])

  const weeklyCounts = useMemo(() => {
    const weeks = new Map<string, number>()
    submissions.forEach(submission => {
      const date = new Date(submission.submitted_at)
      const weekStart = new Date(date)
      weekStart.setDate(date.getDate() - ((date.getDay() + 6) % 7))
      const key = weekStart.toISOString().slice(0, 10)
      weeks.set(key, (weeks.get(key) ?? 0) + 1)
    })
    return [...weeks.entries()].sort(([a], [b]) => a.localeCompare(b)).slice(-8)
  }, [submissions])

  const weeklyReviewRequestCounts = useMemo(() => {
    const weeks = new Map<string, number>()
    reviewRequests.forEach(request => {
      const date = new Date(request.requested_at)
      const weekStart = new Date(date)
      weekStart.setDate(date.getDate() - ((date.getDay() + 6) % 7))
      const key = weekStart.toISOString().slice(0, 10)
      weeks.set(key, (weeks.get(key) ?? 0) + 1)
    })
    return [...weeks.entries()].sort(([a], [b]) => a.localeCompare(b)).slice(-8)
  }, [reviewRequests])

  const taskTypeCounts = useMemo(() => {
    const counts = new Map<string, number>()
    submissions.forEach(submission => {
      const label = `${submission.task_1.task_type_name} / ${submission.task_2.task_type_name}`
      counts.set(label, (counts.get(label) ?? 0) + 1)
    })
    return [...counts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 8)
  }, [submissions])

  return (
    <main className="teacher-dashboard">
      <WelcomeBanner
        firstName={firstName}
        role="teacher"
        teacherSummary={{
          activeStudents: students.length,
          totalSubmissions: submissions.length,
          averageBandScore: averageBand,
          pendingReviews: myPendingReviews,
        }}
      />

      {loadError && (
        <div className="teacher-api-error" role="alert">
          <p>{loadError}</p>
          <button type="button" onClick={() => void loadData()}>Retry</button>
        </div>
      )}
      {assignmentLoadError && (
        <div className="teacher-api-error" role="alert">
          <p>{assignmentLoadError}</p>
          <button type="button" onClick={() => void loadData()}>Retry</button>
        </div>
      )}

      <section className="teacher-stat-grid" aria-label="Teacher overview">
        <button
          type="button"
          className="teacher-stat-card teacher-stat-card--actionable"
          aria-label={`Show ${myPendingReviews} pending reviews assigned to you`}
          onClick={() => {
            setActiveTab('submissions')
            setStudentFilter('all')
            setStatusFilter('my-pending')
            setExpandedSubmission(null)
          }}
        >
          <span className="teacher-stat-icon teacher-stat-icon--alert" aria-hidden="true">⚑</span>
          <div>
            <p className="teacher-stat-label">My Pending Reviews</p>
            <p className="teacher-stat-value">{loading ? '…' : myPendingReviews}</p>
            <p className="teacher-stat-note">{myPendingReviews > 0 ? 'Assigned to you' : 'None assigned'}</p>
          </div>
        </button>
        <button
          type="button"
          className="teacher-stat-card teacher-stat-card--actionable"
          aria-label={`Show ${pendingReviews} pending review requests`}
          onClick={() => {
            setActiveTab('submissions')
            setStudentFilter('all')
            setStatusFilter('Review Requested')
            setExpandedSubmission(null)
          }}
        >
          <span className="teacher-stat-icon teacher-stat-icon--alert" aria-hidden="true">⚑</span>
          <div>
            <p className="teacher-stat-label">Pending Reviews</p>
            <p className="teacher-stat-value">{loading ? '…' : pendingReviews}</p>
            <p className="teacher-stat-note">{pendingReviews > 0 ? 'Needs review' : 'None pending'}</p>
          </div>
        </button>
        <button
          type="button"
          className="teacher-stat-card teacher-stat-card--actionable"
          aria-label={`Show ${reviewsInProgress} reviews in progress`}
          onClick={() => {
            setActiveTab('submissions')
            setStudentFilter('all')
            setStatusFilter('Review in Progress')
            setExpandedSubmission(null)
          }}
        >
          <span className="teacher-stat-icon teacher-stat-icon--alert" aria-hidden="true">↻</span>
          <div>
            <p className="teacher-stat-label">Reviews in Progress</p>
            <p className="teacher-stat-value">{loading ? '…' : reviewsInProgress}</p>
            <p className="teacher-stat-note">{reviewsInProgress > 0 ? 'One task reviewed' : 'None in progress'}</p>
          </div>
        </button>
      </section>

      <div className="teacher-tabs" role="tablist" aria-label="Teacher dashboard sections">
        {([
          ['submissions', 'Submissions'],
          ['students', 'Students'],
          ['metrics', 'Metrics & Trends'],
        ] as const).map(([tab, label]) => (
          <button
            key={tab}
            id={`teacher-tab-${tab}`}
            type="button"
            role="tab"
            aria-selected={activeTab === tab}
            aria-controls={`teacher-panel-${tab}`}
            className={activeTab === tab ? 'teacher-tab is-active' : 'teacher-tab'}
            onClick={() => setActiveTab(tab)}
          >
            {label}
          </button>
        ))}
      </div>

      {activeTab === 'submissions' && (
        <section
          id="teacher-panel-submissions"
          role="tabpanel"
          aria-labelledby="teacher-tab-submissions"
          className="teacher-table-card exam-attempts-card"
        >
          <div className="teacher-table-toolbar">
            <label>
              <span className="teacher-visually-hidden">Filter by student</span>
              <select
                value={studentFilter}
                onChange={event => {
                  setStudentFilter(event.target.value)
                  setSubmissionPage(1)
                }}
              >
                <option value="all">All students</option>
                {studentOptions.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
              </select>
            </label>
            <label>
              <span className="teacher-visually-hidden">Filter by review status</span>
              <select
                value={statusFilter}
                onChange={event => {
                  const nextStatus = event.target.value
                  setStatusFilter(nextStatus)
                  setSubmissionPage(1)
                  if (nextStatus === 'all') {
                    setStudentFilter('all')
                    setExpandedSubmission(null)
                  }
                }}
              >
                <option value="all">All statuses</option>
                <option value="my-pending">My Pending Reviews</option>
                <option value="Pending">Pending</option>
                <option value="Grading Failed">Grading Failed</option>
                <option value="AI Feedback">AI Feedback</option>
                <option value="Review Requested">Review Requested</option>
                <option value="Review in Progress">Review in Progress</option>
                <option value="Teacher Feedback">Teacher Feedback</option>
              </select>
            </label>
            <button
              type="button"
              className="teacher-export-csv-button"
              onClick={() => void exportSubmissions()}
              disabled={filteredSubmissions.length === 0 || loading || isExportingSubmissions}
            >
              {isExportingSubmissions ? 'Preparing CSV…' : 'Export CSV'}
            </button>
            <span className="teacher-results-count">{loading ? 'Loading…' : `${filteredSubmissions.length} results`}</span>
          </div>
          {submissionExportError && (
            <p className="teacher-api-error" role="alert">{submissionExportError}</p>
          )}
          <div className="exam-attempt-table-scroll">
            <table className="exam-attempt-table">
              <thead>
                <tr>
                  {['Date', 'Student', 'Teacher', 'Type', 'Task 1', 'Task 2', 'Overall', 'Status', ''].map(label => (
                    <th key={label} scope="col">{label}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {loading && (
                  <tr><td className="teacher-empty-state" colSpan={9} role="status">Loading submissions…</td></tr>
                )}
                {!loading && !loadError && filteredSubmissions.length === 0 && (
                  <tr><td className="teacher-empty-state" colSpan={9}>No submissions match these filters.</td></tr>
                )}
                {!loading && pageSubmissions.map((submission, index) => {
                  const expanded = expandedSubmission === submission.submission_id
                  const detailsId = `${submission.submission_id}-details`
                  const status = statusDetails(submission)
                  const detail = details[submission.submission_id]
                  const reviewRequest = reviewRequests.find(
                    request => request.submission_id === submission.submission_id,
                  )
                  const detailReviewRequest = details[submission.submission_id]?.review_request
                  const teacherAssignments: { key: number | string; taskNumber: number; teacherName: string }[] =
                    reviewRequest
                      ? [reviewRequest.task_1, reviewRequest.task_2].map(task => ({
                          key: task.request_id,
                          taskNumber: task.task_number,
                          teacherName: fullName(task.assigned_to),
                        }))
                      : detailReviewRequest
                        ? [detailReviewRequest.task_1, detailReviewRequest.task_2].map(task => ({
                            key: task.request_id,
                            taskNumber: task.task_number,
                            teacherName: fullName(task.assigned_to),
                          }))
                        : status.label === 'Teacher Feedback'
                          ? [
                              {
                                taskNumber: 1,
                                teacher: details[submission.submission_id]?.task_1.result?.reviewed_by,
                              },
                              {
                                taskNumber: 2,
                                teacher: details[submission.submission_id]?.task_2.result?.reviewed_by,
                              },
                            ].flatMap(task => task.teacher
                              ? [{
                                  key: `${submission.submission_id}-${task.taskNumber}`,
                                  taskNumber: task.taskNumber,
                                  teacherName: fullName(task.teacher),
                                }]
                              : [])
                          : []

                  return (
                    <Fragment key={submission.submission_id}>
                      <tr
                        className={`attempt-row${expanded ? ' is-expanded' : ''}${index === pageSubmissions.length - 1 && !expanded ? ' is-last' : ''}`}
                        onClick={() => {
                          setExpandedSubmission(expanded ? null : submission.submission_id)
                          if (!expanded) void loadDetail(submission.submission_id)
                        }}
                        onKeyDown={event => {
                          if (event.key === 'Enter' || event.key === ' ') {
                            event.preventDefault()
                            setExpandedSubmission(expanded ? null : submission.submission_id)
                            if (!expanded) void loadDetail(submission.submission_id)
                          }
                        }}
                        tabIndex={0}
                        aria-expanded={expanded}
                        aria-controls={detailsId}
                      >
                        <td>{formatDate(submission.submitted_at)}</td>
                        <td>{fullName(submission.student)}</td>
                        <td>
                          {teacherAssignments.length > 0 ? (
                            <div className="teacher-assigned-reviewers">
                              {teacherAssignments.map(task => (
                                <span key={task.key}>
                                  Task {task.taskNumber}: {task.teacherName}
                                </span>
                              ))}
                            </div>
                          ) : '—'}
                        </td>
                        <td>{submission.exam_type ? `${submission.exam_type[0].toUpperCase()}${submission.exam_type.slice(1)}` : '—'}</td>
                        <td className={`band-score ${scoreClass(submission.task_1.overall_band)}`}>{formatBand(submission.task_1.overall_band)}</td>
                        <td className={`band-score ${scoreClass(submission.task_2.overall_band)}`}>{formatBand(submission.task_2.overall_band)}</td>
                        <td className={`band-score ${scoreClass(submission.overall_band)}`}>{formatBand(submission.overall_band)}</td>
                        <td>
                          <span className={`submission-status teacher-submission-status ${status.className}`} role="status">
                            {status.label}
                          </span>
                        </td>
                        <td className="attempt-expand-indicator" aria-hidden="true">{expanded ? '▲' : '▼'}</td>
                      </tr>
                      {expanded && (
                        <tr id={detailsId} className="attempt-details-row">
                          <td colSpan={9}>
                            {loadingDetailId === submission.submission_id && (
                              <p role="status">Loading submission details…</p>
                            )}
                            {detailError?.id === submission.submission_id && (
                              <div role="alert">
                                <p>{detailError.message}</p>
                                <button type="button" onClick={() => void loadDetail(submission.submission_id, true)}>Retry</button>
                              </div>
                            )}
                            {detail && (
                              <>
                                {detail.review_request && (
                                  <section
                                    className="teacher-review-request-details"
                                    aria-label="Review request details"
                                  >
                                    <h3>Review request</h3>
                                    {([detail.review_request.task_1, detail.review_request.task_2]).map(taskRequest => (
                                      <div className="teacher-review-request-task" key={taskRequest.request_id}>
                                        <div className="teacher-review-assignment">
                                          <strong>
                                            Task {taskRequest.task_number} · {taskRequest.status === 'completed' ? 'Completed' : 'Pending'}
                                          </strong>
                                          <span>Assigned to {fullName(taskRequest.assigned_to)}</span>
                                          <span>
                                            Student comment: {taskRequest.student_comment || 'No comment provided.'}
                                          </span>
                                        </div>
                                        {taskRequest.status === 'pending'
                                          && detail.review_request?.status === 'pending' && (
                                          <button
                                            type="button"
                                            className="teacher-cancel-feedback-button"
                                            onClick={() => {
                                              if (editingAssignmentId === submission.submission_id) {
                                                setEditingAssignmentId(null)
                                                setSelectedTeacherId(null)
                                                return
                                              }
                                              setEditingAssignmentId(submission.submission_id)
                                              setSelectedTeacherId(String(
                                                detail.review_request?.assigned_to?.user_id
                                                  ?? detail.review_request?.task_1.assigned_to.user_id
                                                  ?? userID,
                                              ))
                                            }}
                                          >
                                            Change assignment
                                          </button>
                                        )}
                                      </div>
                                    ))}
                                    {editingAssignmentId === submission.submission_id
                                      && detail.review_request.status === 'pending' && (
                                      <div className="teacher-reassign-form" aria-label="Change review assignment">
                                        <label>
                                          Assign pending tasks to
                                          <select
                                            value={selectedTeacherId ?? ''}
                                            disabled={reassigningId === submission.submission_id}
                                            onChange={event => setSelectedTeacherId(event.target.value)}
                                          >
                                            <option value={userID}>Me</option>
                                            {availableTeachers
                                              .filter(teacher => teacher.user_id !== userID)
                                              .map(teacher => (
                                                <option key={teacher.user_id} value={teacher.user_id}>
                                                  {fullName(teacher)} · {teacher.pending_review_requests} pending
                                                </option>
                                              ))}
                                          </select>
                                        </label>
                                        <button
                                          type="button"
                                          className="teacher-cancel-feedback-button"
                                          disabled={
                                            reassigningId === submission.submission_id
                                            || !selectedTeacherId
                                            || selectedTeacherId === String(
                                              detail.review_request.assigned_to?.user_id
                                                ?? detail.review_request.task_1.assigned_to.user_id,
                                            )
                                          }
                                          onClick={() => {
                                            if (selectedTeacherId) {
                                              void reassignRequest(submission.submission_id, selectedTeacherId)
                                            }
                                          }}
                                        >
                                          {reassigningId === submission.submission_id ? 'Confirming…' : 'Confirm'}
                                        </button>
                                        <button
                                          type="button"
                                          className="teacher-cancel-feedback-button"
                                          disabled={reassigningId === submission.submission_id}
                                          onClick={() => {
                                            setEditingAssignmentId(null)
                                            setSelectedTeacherId(null)
                                            setReassignError(null)
                                          }}
                                        >
                                          Cancel
                                        </button>
                                      </div>
                                    )}
                                    {reassignError?.id === submission.submission_id && (
                                      <p className="teacher-api-error" role="alert">{reassignError.message}</p>
                                    )}
                                  </section>
                                )}
                                <SubmissionDetail
                                  detail={detail}
                                  responseLabel="Student response"
                                  renderTaskFooter={task => {
                                    const taskNumber = task.task_number === 1 ? 1 : 2
                                    const taskRequest = detail.review_request?.[
                                      taskNumber === 1 ? 'task_1' : 'task_2'
                                    ]
                                    const isEditing = editingReview?.submissionId === submission.submission_id
                                      && editingReview.taskNumber === taskNumber
                                    const isSaving = savingReview?.submissionId === submission.submission_id
                                      && savingReview.taskNumber === taskNumber
                                    const taskError = reviewError?.submissionId === submission.submission_id
                                      && reviewError.taskNumber === taskNumber
                                      ? reviewError.message
                                      : null
                                    const canReview = Boolean(
                                      detail.review_request
                                      && detail.review_request.status === 'pending'
                                      && taskRequest?.status === 'pending'
                                      && task.grading_state === 'ai_graded'
                                    )

                                    return (
                                      <section className="teacher-task-feedback-editor">
                                        {isEditing && reviewDraft ? (
                                          <div className="teacher-review-form">
                                            <label>
                                              Overall comments
                                              <textarea
                                                rows={3}
                                                value={reviewDraft.feedback_summary}
                                                onChange={event => setReviewDraft(current => current
                                                  ? { ...current, feedback_summary: event.target.value }
                                                  : current)}
                                                required
                                              />
                                            </label>
                                            {CRITERIA.map(({ key, label }) => {
                                              const criterion = reviewDraft.criteria[key]
                                              return (
                                                <fieldset className="teacher-review-criterion" key={key}>
                                                  <legend>{label}</legend>
                                                  <label>
                                                    Score (0–9)
                                                    <input
                                                      type="number"
                                                      min="0"
                                                      max="9"
                                                      step="1"
                                                      value={criterion.band}
                                                      onChange={event => updateCriterion(key, current => ({
                                                        ...current,
                                                        band: event.target.value,
                                                      }))}
                                                      required
                                                    />
                                                  </label>
                                                  <label>
                                                    Criterion comment
                                                    <textarea
                                                      rows={3}
                                                      value={criterion.comment}
                                                      onChange={event => updateCriterion(key, current => ({
                                                        ...current,
                                                        comment: event.target.value,
                                                      }))}
                                                      required
                                                    />
                                                  </label>
                                                  <div className="teacher-review-annotations">
                                                    <strong>Annotations</strong>
                                                    {criterion.annotations.map((annotation, annotationIndex) => (
                                                      <div className="teacher-review-annotation" key={annotationIndex}>
                                                        <label>
                                                          Quote from response
                                                          <textarea
                                                            rows={2}
                                                            value={annotation.quote}
                                                            onChange={event => updateCriterion(key, current => ({
                                                              ...current,
                                                              annotations: current.annotations.map((item, index) => (
                                                                index === annotationIndex
                                                                  ? { ...item, quote: event.target.value }
                                                                  : item
                                                              )),
                                                            }))}
                                                          />
                                                        </label>
                                                        <label>
                                                          Annotation feedback
                                                          <textarea
                                                            rows={2}
                                                            value={annotation.feedback}
                                                            onChange={event => updateCriterion(key, current => ({
                                                              ...current,
                                                              annotations: current.annotations.map((item, index) => (
                                                                index === annotationIndex
                                                                  ? { ...item, feedback: event.target.value }
                                                                  : item
                                                              )),
                                                            }))}
                                                          />
                                                        </label>
                                                        <button
                                                          type="button"
                                                          className="teacher-cancel-feedback-button"
                                                          onClick={() => updateCriterion(key, current => ({
                                                            ...current,
                                                            annotations: current.annotations.filter((_, index) => index !== annotationIndex),
                                                          }))}
                                                        >
                                                          Remove annotation
                                                        </button>
                                                      </div>
                                                    ))}
                                                    {criterion.annotations.length < 4 && (
                                                      <button
                                                        type="button"
                                                        className="teacher-cancel-feedback-button"
                                                        onClick={() => updateCriterion(key, current => ({
                                                          ...current,
                                                          annotations: [...current.annotations, { quote: '', feedback: '' }],
                                                        }))}
                                                      >
                                                        Add annotation
                                                      </button>
                                                    )}
                                                  </div>
                                                </fieldset>
                                              )
                                            })}
                                            {taskError && <p className="teacher-api-error" role="alert">{taskError}</p>}
                                            <div className="teacher-task-feedback-actions">
                                              <button
                                                type="button"
                                                className="teacher-edit-feedback-button"
                                                disabled={Boolean(savingReview)}
                                                onClick={() => void saveReview()}
                                              >
                                                {isSaving ? 'Saving review…' : 'Save review'}
                                              </button>
                                              <button
                                                type="button"
                                                className="teacher-cancel-feedback-button"
                                                disabled={Boolean(savingReview)}
                                                onClick={() => {
                                                  setEditingReview(null)
                                                  setReviewDraft(null)
                                                  setReviewError(null)
                                                }}
                                              >
                                                Cancel
                                              </button>
                                            </div>
                                          </div>
                                        ) : (
                                          <>
                                            {taskError && <p className="teacher-api-error" role="alert">{taskError}</p>}
                                            <div className="teacher-task-feedback-actions">
                                              <button
                                                type="button"
                                                className="teacher-edit-feedback-button"
                                                disabled={!canReview}
                                                title={!canReview
                                                  ? 'Feedback can only be edited while this task has a pending review request.'
                                                  : undefined}
                                                onClick={() => startReview(submission.submission_id, task)}
                                              >
                                                Edit Feedback
                                              </button>
                                            </div>
                                          </>
                                        )}
                                      </section>
                                    )
                                  }}
                                />
                                {reviewRequest && !detail.review_request && (
                                  <p role="status">The review request is in the queue. Reload the details to see its assignment.</p>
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
          {!loading && !loadError && filteredSubmissions.length > 0 && (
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
                  {Math.min(currentSubmissionPage * submissionsPerPage, filteredSubmissions.length)}
                  {' '}of {filteredSubmissions.length}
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
        </section>
      )}

      {activeTab === 'students' && (
        <section
          id="teacher-panel-students"
          role="tabpanel"
          aria-labelledby="teacher-tab-students"
          className="teacher-table-card"
        >
          <div className="teacher-table-scroll">
            <table className="teacher-table">
              <thead>
                <tr>
                  {([
                    ['name', 'Student'],
                    ['submissions', 'Submissions'],
                    ['averageBand', 'Average Band'],
                    ['trend', 'Recent Trend'],
                  ] as const).map(([key, label]) => (
                    <th
                      key={key}
                      aria-sort={studentSort.key === key ? studentSort.direction : 'none'}
                    >
                    <button
                      type="button"
                      className="teacher-sort-button"
                      onClick={() => sortStudentsBy(key)}
                    >
                      {label}
                      <span aria-hidden="true">
                        {studentSort.key === key
                          ? studentSort.direction === 'ascending' ? ' ↑' : ' ↓'
                          : ' ↕'}
                      </span>
                    </button>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {!loading && students.length === 0 && (
                  <tr><td className="teacher-empty-state" colSpan={4}>No students have submitted exams yet.</td></tr>
                )}
                {sortedStudents.map(student => (
                  <Fragment key={student.id}>
                    <tr>
                      <td className="teacher-student-name">
                        <div>{student.name}</div>
                        <button
                          type="button"
                          className="teacher-expand-button"
                          aria-expanded={expandedStudent === student.id}
                          aria-controls={`teacher-student-submissions-${student.id}`}
                          onClick={() => setExpandedStudent(
                            expandedStudent === student.id ? null : student.id,
                          )}
                        >
                          {expandedStudent === student.id ? 'Hide recent submissions' : 'View recent submissions'}
                        </button>
                      </td>
                      <td>{student.submissions}</td>
                      <td className={student.averageBand === null ? '' : teacherScoreClass(student.averageBand)}>
                        {formatBand(student.averageBand)}
                      </td>
                      <td>{student.trend}</td>
                    </tr>
                    {expandedStudent === student.id && (
                      <tr>
                        <td colSpan={4}>
                          <div className="teacher-student-detail" id={`teacher-student-submissions-${student.id}`}>
                            <strong>Recent submissions for {student.email}</strong>
                            {[...student.attempts]
                              .sort((a, b) => b.submitted_at.localeCompare(a.submitted_at))
                              .slice(0, 3)
                              .map(attempt => (
                                <p key={attempt.submission_id}>
                                  <span>{formatDate(attempt.submitted_at)} · {attempt.exam_type ?? 'Exam'}</span>
                                  <span>
                                    {formatBand(attempt.task_1.overall_band)} / {formatBand(attempt.task_2.overall_band)}
                                    {' · '}{statusDetails(attempt).label}
                                  </span>
                                </p>
                              ))}
                          </div>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                ))}
                {loading && <tr><td className="teacher-empty-state" colSpan={4}>Loading students…</td></tr>}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {activeTab === 'metrics' && (
        <section
          id="teacher-panel-metrics"
          role="tabpanel"
          aria-labelledby="teacher-tab-metrics"
          className="teacher-metrics-grid"
        >
          <article className="teacher-metric-card">
            <h2>Band Score Distribution</h2>
            {bandCounts.every(item => item.count === 0) ? (
              <p className="teacher-empty-state">No overall band scores are available.</p>
            ) : (
              <div className="teacher-chart teacher-distribution-chart">
                {bandCounts.map(item => (
                  <div className="teacher-chart-column" key={item.label}>
                    <span>{item.count}</span>
                    <div style={{ height: `${Math.max(3, (item.count / Math.max(...bandCounts.map(entry => entry.count))) * 80)}px` }} />
                    <span>{item.label}</span>
                  </div>
                ))}
              </div>
            )}
          </article>
          <article className="teacher-metric-card">
            <h2>Submissions Per Week</h2>
            {weeklyCounts.length === 0 ? (
              <p className="teacher-empty-state">No submission dates are available.</p>
            ) : (
              <div className="teacher-chart teacher-weekly-chart">
                {weeklyCounts.map(([week, count]) => (
                  <div className="teacher-chart-column" key={week}>
                    <span>{count}</span>
                    <div style={{ height: `${Math.max(3, (count / Math.max(...weeklyCounts.map(([, value]) => value))) * 80)}px` }} />
                    <span>{formatDate(week)}</span>
                  </div>
                ))}
              </div>
            )}
          </article>
          <article className="teacher-metric-card">
            <h2>Exam Types</h2>
            {taskTypeCounts.length === 0 ? (
              <p className="teacher-empty-state">No exam submissions are available.</p>
            ) : (
              <div className="teacher-task-breakdown">
                {taskTypeCounts.map(([label, count]) => (
                  <div className="teacher-task-row" key={label}>
                    <div><span>{label}</span><span>{count}</span></div>
                    <div className="teacher-progress-track">
                      <div
                        className="teacher-progress--green"
                        style={{ width: `${(count / Math.max(...taskTypeCounts.map(([, value]) => value))) * 100}%` }}
                      />
                    </div>
                  </div>
                ))}
              </div>
            )}
          </article>
          <article className="teacher-metric-card">
            <h2>Review Requests Per Week</h2>
            {weeklyReviewRequestCounts.length === 0 ? (
              <p className="teacher-empty-state">No review requests are available.</p>
            ) : (
              <>
                <div className="teacher-chart teacher-weekly-chart">
                  {weeklyReviewRequestCounts.map(([week, count]) => (
                    <div className="teacher-chart-column" key={week}>
                      <span>{count}</span>
                      <div style={{
                        height: `${Math.max(3, (count / Math.max(...weeklyReviewRequestCounts.map(([, value]) => value))) * 80)}px`,
                      }} />
                      <span>{formatDate(week)}</span>
                    </div>
                  ))}
                </div>
                <p className="teacher-metric-note">
                  Includes pending and completed requests; cancelled requests are excluded.
                </p>
              </>
            )}
          </article>
        </section>
      )}
    </main>
  )
}

export default TeacherDashboard
