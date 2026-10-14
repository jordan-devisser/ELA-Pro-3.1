import './ExamScreen.css'
import { useEffect, useMemo, useState } from 'react'

interface ExamPageProps {
  userID: number
  onReturnToDashboard: () => void
}

type TaskType = 'task1' | 'task2'

const EXAM_DURATION_SECONDS = 60 * 60

function ExamPage({ userID, onReturnToDashboard }: ExamPageProps) {
  const accent = '#2563EB'

  const [activeTask, setActiveTask] = useState<TaskType>('task1')
  const [examType, setExamType] = useState<'general' | 'academic' | null>(null)
  const [showSubmitConfirmation, setShowSubmitConfirmation] = useState(false)
  const [isSubmitted, setIsSubmitted] = useState(false)

  const [task1Response, setTask1Response] = useState('')

  const [task2Response, setTask2Response] = useState('')

  const [timeRemaining, setTimeRemaining] = useState(EXAM_DURATION_SECONDS)

  const [saveStatus, setSaveStatus] = useState('Draft Saved')

  /*
    Placeholder question data.
    Replace with API response later.
  */

  const task1Question = {
    title: 'Task 1',
    instructions: examType === 'general'
      ? 'You recently bought an item from a shop and discovered a problem with it. Write a letter to the shop manager. In your letter, describe the item and the problem, explain what you have done so far, and say what you would like the manager to do.'
      : 'The graph below shows radio and television audiences throughout the day in 1992.\nSummarise the information by selecting and reporting the main features, and make comparisons where relevant.'
  }

  const task1ImageUrl = 'https://i.postimg.cc/xTDFVrFC/Screenshot-2026-10-12-213916.png'

  const task2Question = {
    title: 'Task 2',
    instructions:
      'Some people believe that governments should spend more money on public transport, while others think funding should be directed towards road improvements. Discuss both views and give your own opinion.'
  }

  useEffect(() => {
    if (!examType || isSubmitted) {
      return
    }

    const timer = setInterval(() => {
      setTimeRemaining(current => {
        if (current <= 1) {
          clearInterval(timer)
          return 0
        }
        return current - 1
      })
    }, 1000)

    return () => clearInterval(timer)
  }, [examType, isSubmitted])

  useEffect(() => {
    if (examType && timeRemaining === 0) {
      setShowSubmitConfirmation(false)
      setIsSubmitted(true)
    }
  }, [examType, timeRemaining])

  useEffect(() => {
    localStorage.removeItem(`task1-${userID}`)
    localStorage.removeItem(`task2-${userID}`)
    localStorage.removeItem(`exam-timer-${userID}`)
  }, [userID])

  useEffect(() => {
    if (!examType) {
      return
    }

    const autoSave = setInterval(() => {
      setSaveStatus('Saving...')

      localStorage.setItem(`task1-${userID}`, task1Response)
      localStorage.setItem(`task2-${userID}`, task2Response)

      setTimeout(() => {
        setSaveStatus('Draft Saved')
      }, 1000)
    }, 15000)

    return () => clearInterval(autoSave)
  }, [examType, task1Response, task2Response, userID])

  const activeResponse =
    activeTask === 'task1' ? task1Response : task2Response

  const setActiveResponse = (value: string) => {
    if (activeTask === 'task1') {
      setTask1Response(value)
      return
    }

    setTask2Response(value)
  }

  const wordCount = (text: string) =>
    text
      .trim()
      .split(/\s+/)
      .filter(Boolean).length

  const task1Words = useMemo(
    () => wordCount(task1Response),
    [task1Response]
  )

  const task2Words = useMemo(
    () => wordCount(task2Response),
    [task2Response]
  )

  const formatTime = (seconds: number) => {
    const hours = Math.floor(seconds / 3600)
    const minutes = Math.floor((seconds % 3600) / 60)
    const secs = seconds % 60

    return [
      hours.toString().padStart(2, '0'),
      minutes.toString().padStart(2, '0'),
      secs.toString().padStart(2, '0')
    ].join(':')
  }

  const timerColour =
    timeRemaining <= 300
      ? '#DC2626'
      : timeRemaining <= 900
      ? '#EA580C'
      : accent

  const currentQuestion =
    activeTask === 'task1'
      ? task1Question
      : task2Question

  const saveDraft = () => {
    localStorage.setItem(`task1-${userID}`, task1Response)
    localStorage.setItem(`task2-${userID}`, task2Response)
    setSaveStatus('Draft Saved')
  }

  const confirmSubmitExam = () => {
    console.log({
      task1Response,
      task2Response,
      userID
    })

    setShowSubmitConfirmation(false)
    setIsSubmitted(true)
  }

  if (!examType) {
    return (
      <main className="exam-page">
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
                onClick={() => setExamType('general')}
              >
                General
              </button>
              <button
                type="button"
                className="exam-type-button"
                onClick={() => setExamType('academic')}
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
            IELTS Writing - {examType === 'general' ? 'General' : 'Academic'}
          </h1>
          <p>User ID: {userID}</p>
        </div>

        <div className="exam-meta">
          <div
            className="exam-timer"
            style={{ color: timerColour }}
          >
            ⏱ {formatTime(timeRemaining)}
          </div>

          <div className="save-status">
            ✓ {saveStatus}
          </div>
        </div>
      </header>

      <nav className="task-tabs">
        <button
          className={activeTask === 'task1' ? 'active' : ''}
          onClick={() => setActiveTask('task1')}
          style={{
            background:
              activeTask === 'task1'
                ? accent
                : 'white'
          }}
        >
          Task 1
        </button>

        <button
          className={activeTask === 'task2' ? 'active' : ''}
          onClick={() => setActiveTask('task2')}
          style={{
            background:
              activeTask === 'task2'
                ? accent
                : 'white'
          }}
        >
          Task 2
        </button>
      </nav>

      <section className="exam-content">
        <aside className="question-panel">
          <h2>{currentQuestion.title}</h2>

          <p className="task-requirement">
            {activeTask === 'task1'
              ? 'Minimum 150 words'
              : 'Minimum 250 words'}
          </p>

          <p>{currentQuestion.instructions}</p>

          {activeTask === 'task1' && examType === 'academic' && (
            <div className="question-image">
              <img
                src={task1ImageUrl}
                alt="Graph showing radio and television audiences throughout the day"
              />
            </div>
          )}
        </aside>

        <section className="editor-panel">
          <div className="editor-header">
            <h2>Your Response</h2>

            <div>
              Words:{' '}
              {activeTask === 'task1'
                ? task1Words
                : task2Words}
            </div>
          </div>

          <textarea
            value={activeResponse}
            onChange={event =>
              setActiveResponse(event.target.value)
            }
            className="essay-editor"
            placeholder="Start writing here..."
          />
        </section>
      </section>

      <footer className="exam-footer">
        <div className="word-summary">
          <span
            style={{
              color:
                task1Words >= 150
                  ? 'green'
                  : '#DC2626'
            }}
          >
            Task 1: {task1Words} words
          </span>

          <span
            style={{
              color:
                task2Words >= 250
                  ? 'green'
                  : '#DC2626'
            }}
          >
            Task 2: {task2Words} words
          </span>
        </div>

        <div className="footer-actions">
          <button
            onClick={saveDraft}
            className="save-button"
          >
            Save Draft
          </button>

          <button
            onClick={() => setShowSubmitConfirmation(true)}
            className="submit-button"
            style={{ background: accent }}
          >
            Submit
          </button>
        </div>
      </footer>

      {showSubmitConfirmation && (
        <div className="submit-confirm-backdrop">
          <section
            className="submit-confirm-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="submit-confirm-title"
          >
            <h2 id="submit-confirm-title">Submit Essays?</h2>
            <p>You will not be able to edit your responses after submission.</p>
            <div className="submit-confirm-actions">
              <button
                type="button"
                className="save-button"
                onClick={() => setShowSubmitConfirmation(false)}
              >
                Cancel
              </button>
              <button
                type="button"
                className="submit-button"
                style={{ background: accent }}
                onClick={confirmSubmitExam}
              >
                Submit Essays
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