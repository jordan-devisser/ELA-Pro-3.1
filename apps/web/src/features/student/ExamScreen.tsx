import './ExamScreen.css'
import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { type ExamTaskKey, useExamSubmission } from './useExamSubmission'

interface ExamPageProps {
  userID: number
  preview?: boolean
  onReturnToDashboard: () => void
}

function wordCount(text: string) {
  return text.trim().split(/\s+/).filter(Boolean).length
}

function formatTime(seconds: number) {
  const totalMinutes = Math.floor(seconds / 60)
  const remainingSeconds = seconds % 60

  return `${totalMinutes.toString().padStart(2, '0')}:${remainingSeconds.toString().padStart(2, '0')}`
}

function ExamPage({ userID, preview = false, onReturnToDashboard }: ExamPageProps) {
  const accent = '#2563EB'
  const [activeTask, setActiveTask] = useState<ExamTaskKey>('task1')
  const [showSubmitConfirmation, setShowSubmitConfirmation] = useState(false)
  const [showAbandonConfirmation, setShowAbandonConfirmation] = useState(false)
  const {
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
  } = useExamSubmission({ preview })

  const task1Words = useMemo(() => wordCount(responses.task1), [responses.task1])
  const task2Words = useMemo(() => wordCount(responses.task2), [responses.task2])
  const underMinimumTasks = exam
    ? [
        task1Words < exam.task_1.min_words
          ? `Task 1 (${task1Words}/${exam.task_1.min_words} words)`
          : null,
        task2Words < exam.task_2.min_words
          ? `Task 2 (${task2Words}/${exam.task_2.min_words} words)`
          : null,
      ].filter((task): task is string => task !== null)
    : []
  const activeTaskData = exam
    ? activeTask === 'task1' ? exam.task_1 : exam.task_2
    : null
  const timerColour =
    timeRemaining <= 300 ? '#DC2626' : timeRemaining <= 900 ? '#EA5808' : accent

  if (isLoading) {
    return <main className="exam-page" role="status">Loading your exam...</main>
  }

  if (!exam) {
    return (
      <main className="exam-page">
        {error && (
          <div className="exam-api-error" role="alert">
            <p>{error}</p>
            {quotaError && (
              <p>
                Your submission allowance resets on {new Date(quotaError.resetsAt).toLocaleString('en-AU')}.
                {' '}<Link to="/account">Upgrade your subscription</Link>
              </p>
            )}
          </div>
        )}
        <div className="exam-type-backdrop">
          <section
            className="exam-type-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="exam-type-title"
          >
            <h1 id="exam-type-title">Choose IELTS Writing Test</h1>
            <p>Select the test type to continue.</p>
            <div className="exam-type-options">
              <button
                type="button"
                className="exam-type-button"
                onClick={() => void startExam('general')}
              >
                General
              </button>
              <button
                type="button"
                className="exam-type-button"
                onClick={() => void startExam('academic')}
              >
                Academic
              </button>
            </div>
          </section>
        </div>
      </main>
    )
  }

  return (
    <main className="exam-page">
      <header className="exam-header">
        <div>
          <h1>
            IELTS Writing - {exam.exam_type ? exam.exam_type[0].toUpperCase() + exam.exam_type.slice(1) : 'Test'}
          </h1>
        </div>
      </header>

      {error && (
        <div className="exam-api-error" role="alert">
          <p>{error}</p>
          {quotaError && (
            <p>
              Your submission allowance resets on {new Date(quotaError.resetsAt).toLocaleString('en-AU')}.
              {' '}<Link to="/account">Upgrade your subscription</Link>
            </p>
          )}
        </div>
      )}

      <nav className="task-tabs">
        <div className="task-tab-buttons">
          <button
            type="button"
            className={activeTask === 'task1' ? 'active' : ''}
            onClick={() => setActiveTask('task1')}
            style={{ background: activeTask === 'task1' ? accent : 'white' }}
          >
            Task 1
          </button>
          <button
            type="button"
            className={activeTask === 'task2' ? 'active' : ''}
            onClick={() => setActiveTask('task2')}
            style={{ background: activeTask === 'task2' ? accent : 'white' }}
          >
            Task 2
          </button>
        </div>

        <div className="exam-meta">
          <div className="exam-user-id">User ID: {userID}</div>
          <div className="exam-timer" style={{ color: timerColour }}>
            ⏱ {formatTime(timeRemaining)}
          </div>
        </div>
      </nav>

      <section className="exam-content">
        <aside className="question-panel">
          <h2>{activeTaskData?.task_type_name ?? (activeTask === 'task1' ? 'Task 1' : 'Task 2')}</h2>
          <p className="task-requirement">Minimum {activeTaskData?.min_words ?? 0} words</p>
          <p>{activeTaskData?.instruction}</p>
          {activeTaskData?.image_url && (
            <div className="question-image">
              <img src={activeTaskData.image_url} alt="Exam question image" />
            </div>
          )}
        </aside>

        <section className="editor-panel">
          <div className="editor-header">
            <h2>Your Response</h2>
            <div>Words: {activeTask === 'task1' ? task1Words : task2Words}</div>
          </div>
          <textarea
            value={responses[activeTask]}
            onChange={event => updateResponse(activeTask, event.target.value)}
            className="essay-editor"
            placeholder="Start writing here..."
            disabled={isSubmitting || isSubmitted || timeRemaining === 0}
          />
        </section>
      </section>

      <footer className="exam-footer">
        <div className="word-summary">
          <span style={{ color: task1Words >= exam.task_1.min_words ? 'green' : '#DC2626' }}>
            Task 1: {task1Words} words
          </span>
          <span style={{ color: task2Words >= exam.task_2.min_words ? 'green' : '#DC2626' }}>
            Task 2: {task2Words} words
          </span>
        </div>

        <div className="footer-actions">
          <div className="save-status" role="status">{saveStatus}</div>
          <button
            type="button"
            onClick={() => setShowAbandonConfirmation(true)}
            className="exam-abandon-button"
            disabled={isSubmitting || isSubmitted}
          >
            Abandon
          </button>
          <button
            type="button"
            onClick={() => setShowSubmitConfirmation(true)}
            className="submit-button"
            style={{ background: accent }}
            disabled={isSubmitting || isSubmitted}
          >
            Submit
          </button>
        </div>
      </footer>

      {showAbandonConfirmation && !isSubmitted && (
        <div className="submit-confirm-backdrop">
          <section
            className="submit-confirm-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="abandon-confirm-title"
          >
            <h2 id="abandon-confirm-title">Abandon this exam?</h2>
            <p>
              Are you sure you want to abandon this exam? This cannot be undone, and all your work will be lost.
            </p>
            {error && <p className="exam-api-error" role="alert">{error}</p>}
            <div className="submit-confirm-actions">
              <button
                type="button"
                className="save-button"
                onClick={() => setShowAbandonConfirmation(false)}
                disabled={isAbandoning}
              >
                Cancel
              </button>
              <button
                type="button"
                className="exam-abandon-button"
                onClick={() => void abandonExam().then(abandoned => {
                  if (abandoned) {
                    setShowAbandonConfirmation(false)
                    onReturnToDashboard()
                  }
                })}
                disabled={isAbandoning}
              >
                {isAbandoning ? 'Abandoning…' : 'Abandon exam'}
              </button>
            </div>
          </section>
        </div>
      )}

      {showSubmitConfirmation && !isSubmitted && (
        <div className="submit-confirm-backdrop">
          <section
            className="submit-confirm-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="submit-confirm-title"
          >
            <h2 id="submit-confirm-title">Submit Essays?</h2>
            {underMinimumTasks.length > 0 && (
              <div className="submit-word-count-warning" role="alert">
                <strong>Below the minimum word count</strong>
                <p>
                  {underMinimumTasks.join(' and ')}. Are you sure you would like to submit?
                  Submissions below the minimum word count will be marked down.
                </p>
              </div>
            )}
            <p>You will not be able to edit your responses after submission.</p>
            <div className="submit-confirm-actions">
              <button
                type="button"
                className="save-button"
                onClick={() => setShowSubmitConfirmation(false)}
                disabled={isSubmitting}
              >
                Cancel
              </button>
              <button
                type="button"
                className="submit-button"
                style={{ background: accent }}
                onClick={() => void submitExam()}
                disabled={isSubmitting}
              >
                {isSubmitting ? 'Submitting...' : 'Submit Essays'}
              </button>
            </div>
          </section>
        </div>
      )}

      {isSubmitted && (
        <div className="submit-confirm-backdrop">
          <section
            className="submit-confirm-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="submission-success-title"
          >
            <h2 id="submission-success-title">The essays have been submitted!</h2>
            <p>Task 1: {task1Words} words</p>
            <p>Task 2: {task2Words} words</p>
            <div className="submit-confirm-actions">
              <button
                type="button"
                className="submit-button"
                style={{ background: accent }}
                onClick={onReturnToDashboard}
              >
                Return to Dashboard
              </button>
            </div>
          </section>
        </div>
      )}
    </main>
  )
}

export default ExamPage
