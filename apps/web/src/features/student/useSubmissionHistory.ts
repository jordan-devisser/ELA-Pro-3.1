import { useCallback, useEffect, useMemo, useState } from 'react'
import { InteractionRequiredAuthError } from '@azure/msal-browser'
import { useMsal } from '@azure/msal-react'
import type { CriterionKey, TrendAttempt } from '../../components/ScoreTrend'
import { tokenRequest } from '../../auth/msalConfig'
import toastService from '../../services/toastService'

type ExamType = 'academic' | 'general' | null
export type SubmissionGradingState =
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

export interface SummaryTask {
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

export interface SubmissionSummary {
  submission_id: number
  exam_type: ExamType
  started_at: string
  submitted_at: string | null
  grading_state: SubmissionGradingState
  overall_band: number | null
  task_1: SummaryTask
  task_2: SummaryTask
}

export interface Annotation {
  start_offset: number
  end_offset: number
  quoted_text: string
  feedback: string
}

export interface CriterionResult {
  criterion: string
  name: string
  band: number
  comment: string | null
  annotations: Annotation[]
}

export interface Reviewer {
  user_id: number
  first_name: string
  last_name: string
}

export interface TaskResult {
  revision: number
  grader_type: string
  reviewed_by: Reviewer | null
  graded_at: string
  overall_band: number
  feedback_summary: string | null
  criteria: CriterionResult[]
}

export interface SubmissionTaskDetail extends SummaryTask {
  instruction: string
  image_url: string | null
  min_words: number
  response_text: string
  result: TaskResult | null
}

export type ReviewRequestStatus = 'pending' | 'completed' | 'cancelled'

export interface ReviewRequestTask {
  response_id: number
  task_number: number
  status: ReviewRequestStatus
  student_comment: string | null
  closed_at: string | null
}

export interface ReviewRequest {
  submission_id: number
  requested_at: string
  status: ReviewRequestStatus
  task_1: ReviewRequestTask
  task_2: ReviewRequestTask
}

export interface SubmissionDetail extends Omit<SubmissionSummary, 'task_1' | 'task_2'> {
  task_1: SubmissionTaskDetail
  task_2: SubmissionTaskDetail
  review_request: ReviewRequest | null
}

type ScoredSubmissionSummary = SubmissionSummary & {
  exam_type: Exclude<ExamType, null>
  overall_band: number
  task_1: SummaryTask & { overall_band: number; criteria: Record<CriterionName, number> | null }
  task_2: SummaryTask & { overall_band: number; criteria: Record<CriterionName, number> | null }
}

interface ApiErrorBody {
  detail?: string | {
    code?: string
    message?: string
    quota?: 'submissions' | 'reviews'
    used?: number
    limit?: number
    resets_at?: string
    can_buy_extra?: boolean
    extra_price?: string | number | null
  }
}

class ApiRequestError extends Error {
  readonly detail?: Exclude<ApiErrorBody['detail'], string | undefined>

  constructor(
    message: string,
    detail?: Exclude<ApiErrorBody['detail'], string | undefined>,
  ) {
    super(message)
    this.detail = detail
  }
}

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000'
const SUBMISSIONS_PATH = '/api/v1/student/me/submissions'

const hasTrendBands = (attempt: SubmissionSummary): attempt is ScoredSubmissionSummary =>
  attempt.exam_type !== null &&
  typeof attempt.overall_band === 'number' &&
  typeof attempt.task_1.overall_band === 'number' &&
  typeof attempt.task_2.overall_band === 'number'

const trendCriteria = (criteria: Record<CriterionName, number> | null): Record<CriterionKey, number> | null =>
  criteria === null
    ? null
    : {
        taskResponse: criteria.task_response,
        coherenceCohesion: criteria.coherence_cohesion,
        lexicalResource: criteria.lexical_resource,
        grammaticalRange: criteria.grammatical_range_accuracy,
      }

export function useSubmissionHistory() {
  const { instance, accounts, inProgress } = useMsal()
  const [expandedRow, setExpandedRow] = useState<number | null>(null)
  const [submissions, setSubmissions] = useState<SubmissionSummary[]>([])
  const [submissionDetails, setSubmissionDetails] = useState<Record<number, SubmissionDetail>>({})
  const [isLoadingSubmissions, setIsLoadingSubmissions] = useState(true)
  const [submissionError, setSubmissionError] = useState<string | null>(null)
  const [loadingDetailId, setLoadingDetailId] = useState<number | null>(null)
  const [detailError, setDetailError] = useState<{
    id: number
    message: string
    historyLimited: boolean
  } | null>(null)
  const [reviewActionError, setReviewActionError] = useState<{
    id: number
    message: string
    canBuyExtra: boolean
    extraPrice: string | number | null
    quotaExceeded: boolean
  } | null>(null)
  const [reviewActionLoadingId, setReviewActionLoadingId] = useState<number | null>(null)
  const [listRetry, setListRetry] = useState(0)
  const [detailRetry, setDetailRetry] = useState(0)

  const requestApi = useCallback(
    async <T,>(path: string, init?: RequestInit): Promise<T> => {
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
        ...init,
        headers: {
          Accept: 'application/json',
          ...(init?.body ? { 'Content-Type': 'application/json' } : {}),
          ...init?.headers,
          Authorization: `Bearer ${accessToken}`,
        },
      })
      if (!response.ok) {
        const body = (await response.json().catch(() => null)) as ApiErrorBody | null
        const detail = typeof body?.detail === 'string' ? undefined : body?.detail
        const message = typeof body?.detail === 'string'
          ? body.detail
          : typeof detail?.message === 'string'
            ? detail.message
            : `The request failed (${response.status}). Please try again.`
        throw new ApiRequestError(message, detail)
      }
      if (response.status === 204) return undefined as T
      return (await response.json()) as T
    },
    [accounts, instance],
  )

  const refreshSubmissionDetail = useCallback(async (submissionId: number) => {
    const detail = await requestApi<SubmissionDetail>(`${SUBMISSIONS_PATH}/${submissionId}`)
    setSubmissionDetails(current => ({ ...current, [submissionId]: detail }))
  }, [requestApi])

  const loadSubmissionDetails = useCallback(async (submissionIds: number[]) => {
    const details: SubmissionDetail[] = []
    for (let index = 0; index < submissionIds.length; index += 8) {
      const batch = submissionIds.slice(index, index + 8)
      details.push(...await Promise.all(
        batch.map(submissionId =>
          requestApi<SubmissionDetail>(`${SUBMISSIONS_PATH}/${submissionId}`),
        ),
      ))
    }
    setSubmissionDetails(current => ({
      ...current,
      ...Object.fromEntries(details.map(detail => [detail.submission_id, detail])),
    }))
    return details
  }, [requestApi])

  const loadReviewRequests = useCallback(async (submissionIds: number[]) => {
    const details = await loadSubmissionDetails(submissionIds)
    return details.flatMap(detail => detail.review_request ? [detail.review_request] : [])
  }, [loadSubmissionDetails])

  const requestTeacherReview = useCallback(
    async (submissionId: number, task1Comment: string, task2Comment: string, buyExtra = false) => {
      setReviewActionLoadingId(submissionId)
      setReviewActionError(null)
      try {
        const reviewRequest = await requestApi<ReviewRequest>(
          `${SUBMISSIONS_PATH}/${submissionId}/review-request`,
          {
            method: 'POST',
            body: JSON.stringify({
              task_1_comment: task1Comment.trim() || null,
              task_2_comment: task2Comment.trim() || null,
              buy_extra: buyExtra,
            }),
          },
        )
        setSubmissionDetails(current => current[submissionId]
          ? { ...current, [submissionId]: { ...current[submissionId], review_request: reviewRequest } }
          : current)
        toastService.success('Teacher review requested.')
        return true
      } catch (error) {
        let message = error instanceof Error ? error.message : 'Unable to request teacher review.'
        try {
          await refreshSubmissionDetail(submissionId)
        } catch (refreshError) {
          const refreshMessage = refreshError instanceof Error
            ? refreshError.message
            : 'Unable to refresh the submission details.'
          message = `${message} ${refreshMessage}`
        }
        setReviewActionError({
          id: submissionId,
          message,
          canBuyExtra: error instanceof ApiRequestError
            && error.detail?.code === 'quota_exceeded'
            && error.detail.can_buy_extra === true
            && (typeof error.detail.extra_price === 'string' || typeof error.detail.extra_price === 'number'),
          extraPrice: error instanceof ApiRequestError
            && (typeof error.detail?.extra_price === 'string' || typeof error.detail?.extra_price === 'number')
            ? error.detail.extra_price
            : null,
          quotaExceeded: error instanceof ApiRequestError && error.detail?.code === 'quota_exceeded',
        })
        return false
      } finally {
        setReviewActionLoadingId(null)
      }
    },
    [refreshSubmissionDetail, requestApi],
  )

  const cancelTeacherReview = useCallback(
    async (submissionId: number) => {
      setReviewActionLoadingId(submissionId)
      setReviewActionError(null)
      try {
        await requestApi<void>(`${SUBMISSIONS_PATH}/${submissionId}/review-request`, {
          method: 'DELETE',
        })
        setSubmissionDetails(current => current[submissionId]
          ? { ...current, [submissionId]: { ...current[submissionId], review_request: null } }
          : current)
        toastService.success('Teacher review request cancelled.')
        return true
      } catch (error) {
        let message = error instanceof Error ? error.message : 'Unable to cancel teacher review.'
        try {
          await refreshSubmissionDetail(submissionId)
        } catch (refreshError) {
          const refreshMessage = refreshError instanceof Error
            ? refreshError.message
            : 'Unable to refresh the submission details.'
          message = `${message} ${refreshMessage}`
        }
        setReviewActionError({
          id: submissionId,
          message,
          canBuyExtra: false,
          extraPrice: null,
          quotaExceeded: false,
        })
        return false
      } finally {
        setReviewActionLoadingId(null)
      }
    },
    [refreshSubmissionDetail, requestApi],
  )

  useEffect(() => {
    if (inProgress !== 'none') return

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
            historyLimited: error instanceof ApiRequestError && error.detail?.code === 'history_limited',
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

  return {
    cancelTeacherReview,
    detailError,
    expandedRow,
    isLoadingSubmissions,
    loadingDetailId,
    loadReviewRequests,
    loadSubmissionDetails,
    requestTeacherReview,
    reviewActionError,
    reviewActionLoadingId,
    retrySubmissionDetail: () => setDetailRetry(value => value + 1),
    retrySubmissions: () => setListRetry(value => value + 1),
    sortedAttempts,
    submissionDetails,
    submissionError,
    toggleAttemptRow,
    trendPoints,
  }
}
