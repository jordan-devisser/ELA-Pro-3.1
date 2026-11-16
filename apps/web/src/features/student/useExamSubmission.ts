import { useCallback, useEffect, useRef, useState } from 'react'
import { InteractionRequiredAuthError } from '@azure/msal-browser'
import { useMsal } from '@azure/msal-react'
import { tokenRequest } from '../../auth/msalConfig'
import toastService from '../../services/toastService'

export type ExamTaskKey = 'task1' | 'task2'

// Counts words the same way as the API (WORD_COUNT_REGEX in services/api/app/services/submissions.py), so the
// counter matches the word count that is saved and graded: "don't" and "re-enter" are one word, "e.g." is two.
const WORD_REGEX = /[\p{L}\p{M}\p{N}_]+(?:['-]+[\p{L}\p{M}\p{N}_]+)*/gu

export function countWords(text: string) {
  return text.match(WORD_REGEX)?.length ?? 0
}

export type ExamType = 'general' | 'academic'

export interface SubmissionTask {
  task_id: number
  task_type_id: number
  task_type_name: string
  task_number: number
  instruction: string
  image_url: string | null
  min_words: number
  draft_text: string
  word_count: number
  server_saved_at: string
}

export interface SubmissionExam {
  submission_id: number
  exam_type: ExamType | null
  started_at: string
  duration_seconds: number
  ends_at: string
  task_1: SubmissionTask
  task_2: SubmissionTask
}

interface ApiErrorBody {
  detail?: string | {
    code?: string
    message?: string
    quota?: 'submissions' | 'reviews'
    used?: number
    limit?: number
    resets_at?: string
  }
}

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000'
const CURRENT_SUBMISSION_PATH = '/api/v1/student/me/submissions/current'

class ExamApiError extends Error {
  readonly detail?: Exclude<ApiErrorBody['detail'], string | undefined>

  constructor(message: string, detail?: Exclude<ApiErrorBody['detail'], string | undefined>) {
    super(message)
    this.detail = detail
  }
}
const PREVIEW_TASKS: Record<ExamTaskKey, Pick<SubmissionTask, 'task_id' | 'task_type_id' | 'task_type_name' | 'task_number' | 'instruction' | 'image_url' | 'min_words'>> = {
  task1: {
    task_id: 1,
    task_type_id: 1,
    task_type_name: 'Task 1',
    task_number: 1,
    instruction: 'Some people believe that governments should spend more money on public transport, while others think funding should be directed towards road improvements. Discuss both views and give your own opinion.',
    image_url: null,
    min_words: 150,
  },
  task2: {
    task_id: 2,
    task_type_id: 2,
    task_type_name: 'Task 2',
    task_number: 2,
    instruction: 'Some people believe that governments should spend more money on public transport, while others think funding should be directed towards road improvements. Discuss both views and give your own opinion.',
    image_url: null,
    min_words: 250,
  },
}

async function getApiError(response: Response): Promise<ExamApiError> {
  const body = (await response.json().catch(() => null)) as ApiErrorBody | null
  const detail = typeof body?.detail === 'string' ? undefined : body?.detail
  const message = typeof body?.detail === 'string'
    ? body.detail
    : typeof detail?.message === 'string'
      ? detail.message
      : `The request failed (${response.status}). Please try again.`
  return new ExamApiError(message, detail)
}

export function useExamSubmission({
  preview = false,
  autoSubmitOnTimeout = true,
}: { preview?: boolean; autoSubmitOnTimeout?: boolean } = {}) {
  const { instance, accounts, inProgress } = useMsal()
  const [exam, setExam] = useState<SubmissionExam | null>(null)
  const [responses, setResponses] = useState<Record<ExamTaskKey, string>>({
    task1: '',
    task2: '',
  })
  const [timeRemaining, setTimeRemaining] = useState(0)
  const [saveStatus, setSaveStatus] = useState('Draft saved')
  const [error, setError] = useState<string | null>(null)
  const [quotaError, setQuotaError] = useState<{ message: string; resetsAt: string } | null>(null)
  const [isLoading, setIsLoading] = useState(!preview)
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [isAbandoning, setIsAbandoning] = useState(false)
  const [isSubmitted, setIsSubmitted] = useState(false)
  const responsesRef = useRef(responses)
  const examRef = useRef<SubmissionExam | null>(null)
  const savingRef = useRef<Record<ExamTaskKey, boolean>>({ task1: false, task2: false })
  const queuedSaveRef = useRef<Record<ExamTaskKey, boolean>>({ task1: false, task2: false })
  const submittingRef = useRef(false)
  const timeoutSubmitStartedRef = useRef(false)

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
        throw new Error(
          'Unable to get an access token for the exam API. Please sign in again.',
          { cause: tokenError },
        )
      }

      const response = await fetch(`${API_BASE_URL}${path}`, {
        ...init,
        headers: {
          Accept: 'application/json',
          'Content-Type': 'application/json',
          ...init?.headers,
          Authorization: `Bearer ${accessToken}`,
        },
      })
      if (!response.ok) throw await getApiError(response)
      if (response.status === 204) return undefined as T
      return (await response.json()) as T
    },
    [accounts, instance],
  )

  const setCurrentExam = useCallback((nextExam: SubmissionExam) => {
    examRef.current = nextExam
    const nextResponses = {
      task1: nextExam.task_1.draft_text,
      task2: nextExam.task_2.draft_text,
    }
    responsesRef.current = nextResponses
    setResponses(nextResponses)
    setExam(nextExam)
    setTimeRemaining(Math.max(0, Math.ceil((Date.parse(nextExam.ends_at) - Date.now()) / 1000)))
    setSaveStatus('Draft saved')
    setError(null)
    setQuotaError(null)
  }, [])

  useEffect(() => {
    if (preview || inProgress !== 'none') return

    let cancelled = false
    const loadCurrentExam = async () => {
      setIsLoading(true)
      setError(null)
      setQuotaError(null)
      try {
        const current = await requestApi<SubmissionExam>(CURRENT_SUBMISSION_PATH)
        if (!cancelled) setCurrentExam(current)
      } catch (loadError) {
        if (cancelled) return
        if (
          loadError instanceof Error
          && loadError.message === 'No exam is currently in progress for this Student'
        ) {
          setExam(null)
          examRef.current = null
        } else {
          setError(loadError instanceof Error ? loadError.message : 'Unable to load your exam.')
        }
      } finally {
        if (!cancelled) setIsLoading(false)
      }
    }

    void loadCurrentExam()
    return () => {
      cancelled = true
    }
  }, [inProgress, preview, requestApi, setCurrentExam])

  const startExam = useCallback(async (selectedExamType: ExamType) => {
    setIsLoading(true)
    setError(null)
    if (preview) {
      const now = new Date()
      const startedAt = now.toISOString()
      const endsAt = new Date(now.getTime() + 60 * 60 * 1000).toISOString()
      const previewExam: SubmissionExam = {
        submission_id: 0,
        exam_type: selectedExamType,
        started_at: startedAt,
        duration_seconds: 60 * 60,
        ends_at: endsAt,
        task_1: {
          ...PREVIEW_TASKS.task1,
          instruction: selectedExamType === 'general'
            ? 'You recently bought an item from a shop and discovered a problem with it. Write a letter to the shop manager. In your letter, describe the item and the problem, explain what you have done so far, and say what you would like the manager to do.'
            : 'The graph below shows radio and television audiences throughout the day in 1992. Summarise the information by selecting and reporting the main features, and make comparisons where relevant.',
          image_url: selectedExamType === 'academic'
            ? 'https://i.postimg.cc/xTDFVrFC/Screenshot-2026-10-12-213916.png'
            : null,
          draft_text: '',
          word_count: 0,
          server_saved_at: startedAt,
        },
        task_2: {
          ...PREVIEW_TASKS.task2,
          draft_text: '',
          word_count: 0,
          server_saved_at: startedAt,
        },
      }
      setCurrentExam(previewExam)
      setIsLoading(false)
      return
    }
    try {
      const started = await requestApi<SubmissionExam>(
        '/api/v1/student/me/submissions',
        {
          method: 'POST',
          body: JSON.stringify({ exam_type: selectedExamType }),
        },
      )
      setCurrentExam(started)
    } catch (startError) {
      if (startError instanceof Error && startError.message.includes('already in progress')) {
        try {
          const current = await requestApi<SubmissionExam>(CURRENT_SUBMISSION_PATH)
          setCurrentExam(current)
        } catch (loadError) {
          setError(loadError instanceof Error ? loadError.message : 'Unable to load your active exam.')
        }
      } else {
        setError(startError instanceof Error ? startError.message : 'Unable to start the exam.')
        if (
          startError instanceof ExamApiError
          && startError.detail?.code === 'quota_exceeded'
          && startError.detail.quota === 'submissions'
          && typeof startError.detail.resets_at === 'string'
        ) {
          setQuotaError({
            message: startError.message,
            resetsAt: startError.detail.resets_at,
          })
        }
      }
    } finally {
      setIsLoading(false)
    }
  }, [preview, requestApi, setCurrentExam])

  const saveDraft = useCallback(
    async (taskKey: ExamTaskKey) => {
      if (savingRef.current[taskKey]) {
        queuedSaveRef.current[taskKey] = true
        return
      }

      savingRef.current[taskKey] = true
      try {
        do {
          queuedSaveRef.current[taskKey] = false
          const currentExam = examRef.current
          if (!currentExam || submittingRef.current) return
          const task = taskKey === 'task1' ? currentExam.task_1 : currentExam.task_2
          const draftText = responsesRef.current[taskKey]

          setSaveStatus('Saving...')
          if (preview) {
            const updatedTask = {
              ...task,
              draft_text: draftText,
              word_count: countWords(draftText),
              server_saved_at: new Date().toISOString(),
            }
            const nextExam = taskKey === 'task1'
              ? { ...currentExam, task_1: updatedTask }
              : { ...currentExam, task_2: updatedTask }
            examRef.current = nextExam
            setExam(nextExam)
            setSaveStatus('Draft saved')
            return
          }

          const saved = await requestApi<{
            word_count: number
            server_saved_at: string
          }>(
            `/api/v1/student/me/submissions/${currentExam.submission_id}/drafts/${task.task_id}`,
            {
              method: 'PATCH',
              body: JSON.stringify({
                draft_text: draftText,
                base_server_saved_at: task.server_saved_at,
              }),
            },
          )

          const updatedExam = examRef.current
          if (updatedExam?.submission_id === currentExam.submission_id) {
            const updatedTask = {
              ...task,
              draft_text: draftText,
              word_count: saved.word_count,
              server_saved_at: saved.server_saved_at,
            }
            const nextExam = taskKey === 'task1'
              ? { ...updatedExam, task_1: updatedTask }
              : { ...updatedExam, task_2: updatedTask }
            examRef.current = nextExam
            setExam(nextExam)
          }
          setSaveStatus('Draft saved')
          setError(null)
        } while (queuedSaveRef.current[taskKey] && !submittingRef.current)
      } catch (saveError) {
        if (!submittingRef.current) {
          setSaveStatus('Save failed')
          setError(saveError instanceof Error ? saveError.message : 'Unable to save your draft.')
        }
      } finally {
        savingRef.current[taskKey] = false
      }
    },
    [preview, requestApi],
  )

  useEffect(() => {
    if (!exam || isSubmitting || isSubmitted) return
    const timers: number[] = []

    if (responses.task1 !== exam.task_1.draft_text) {
      timers.push(window.setTimeout(() => void saveDraft('task1'), 1000))
    }
    if (responses.task2 !== exam.task_2.draft_text) {
      timers.push(window.setTimeout(() => void saveDraft('task2'), 1000))
    }
    return () => timers.forEach(window.clearTimeout)
  }, [exam, isSubmitted, isSubmitting, responses, saveDraft])

  useEffect(() => {
    if (!exam || isSubmitted) return
    const timer = window.setInterval(() => {
      setTimeRemaining(Math.max(0, Math.ceil((Date.parse(exam.ends_at) - Date.now()) / 1000)))
    }, 1000)
    return () => window.clearInterval(timer)
  }, [exam, isSubmitted])

  const submitExam = useCallback(async () => {
    const currentExam = examRef.current
    if (!currentExam || submittingRef.current || isSubmitted) return
    submittingRef.current = true
    setIsSubmitting(true)
    setError(null)
    if (preview) {
      setIsSubmitted(true)
      setIsSubmitting(false)
      toastService.success('Exam submitted successfully.')
      return
    }
    try {
      await requestApi(
        `/api/v1/student/me/submissions/${currentExam.submission_id}/submit`,
        {
          method: 'POST',
          body: JSON.stringify({
            drafts: [
              { task_id: currentExam.task_1.task_id, draft_text: responsesRef.current.task1 },
              { task_id: currentExam.task_2.task_id, draft_text: responsesRef.current.task2 },
            ],
          }),
        },
      )
      setIsSubmitted(true)
      toastService.success('Exam submitted successfully.')
    } catch (submitError) {
      if (submitError instanceof Error && submitError.message.includes('already been finalized')) {
        setIsSubmitted(true)
        toastService.info('This exam was already submitted.')
      } else {
        setError(submitError instanceof Error ? submitError.message : 'Unable to submit your exam.')
        submittingRef.current = false
      }
    } finally {
      setIsSubmitting(false)
    }
  }, [isSubmitted, preview, requestApi])

  const abandonExam = useCallback(async () => {
    const currentExam = examRef.current
    if (!currentExam || submittingRef.current || isAbandoning || isSubmitted) return false

    submittingRef.current = true
    setIsAbandoning(true)
    setError(null)
    try {
      if (!preview) {
        await requestApi<void>(
          `/api/v1/student/me/submissions/${currentExam.submission_id}/abandon`,
          { method: 'POST' },
        )
      }

      examRef.current = null
      const emptyResponses = { task1: '', task2: '' }
      responsesRef.current = emptyResponses
      setExam(null)
      setResponses(emptyResponses)
      setTimeRemaining(0)
      setSaveStatus('Exam abandoned')
      toastService.success('Exam abandoned.')
      return true
    } catch (abandonError) {
      setError(abandonError instanceof Error ? abandonError.message : 'Unable to abandon your exam.')
      return false
    } finally {
      submittingRef.current = false
      setIsAbandoning(false)
    }
  }, [isAbandoning, isSubmitted, preview, requestApi])

  useEffect(() => {
    if (
      autoSubmitOnTimeout
      && exam
      && timeRemaining === 0
      && !isSubmitted
      && !timeoutSubmitStartedRef.current
    ) {
      timeoutSubmitStartedRef.current = true
      void submitExam()
    }
  }, [autoSubmitOnTimeout, exam, isSubmitted, submitExam, timeRemaining])

  const updateResponse = (taskKey: ExamTaskKey, value: string) => {
    const nextResponses = { ...responsesRef.current, [taskKey]: value }
    responsesRef.current = nextResponses
    setResponses(nextResponses)
  }

  return {
    exam,
    responses,
    timeRemaining,
    saveStatus,
    error,
    quotaError,
    isLoading,
    isSubmitting,
    isAbandoning,
    isSubmitted,
    startExam,
    updateResponse,
    submitExam,
    abandonExam,
  }
}
