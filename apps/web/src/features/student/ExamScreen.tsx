import './ExamScreen.css'
import { useEffect, useMemo, useState } from 'react'

interface ExamPageProps {
  userID: number
}

type TaskType = 'task1' | 'task2'

const EXAM_DURATION_SECONDS = 60 * 60

function ExamPage({ userID }: ExamPageProps) {
  const accent = '#2563EB'

  const [activeTask, setActiveTask] = useState<TaskType>('task1')

  const [task1Response, setTask1Response] = useState(
    localStorage.getItem(`task1-${userID}`) ?? ''
  )

  const [task2Response, setTask2Response] = useState(
    localStorage.getItem(`task2-${userID}`) ?? ''
  )

  const [timeRemaining, setTimeRemaining] = useState(() => {
    const saved = localStorage.getItem(`exam-timer-${userID}`)
    return saved ? Number(saved) : EXAM_DURATION_SECONDS
  })

  const [saveStatus, setSaveStatus] = useState('Draft Saved')

  /*
    Placeholder question data.
    Replace with API response later.
  */

  const task1Question = {
    title: 'Task 1',
    instructions:
      'The graph below shows radio and television audiences throughout the day in 1992.\nSummarise the information by selecting and reporting the main features, and make comparisons where relevant.',
    imageUrl: 'https://res.cloudinary.com/dtz0urit6/image/upload/q_auto:best,f_jpg/cloudinary-tools-uploads/nmpsxcbldd6dm4nhdvwo'
  }

  const task2Question = {
    title: 'Task 2',
    instructions:
      'Some people believe that governments should spend more money on public transport, while others think funding should be directed towards road improvements. Discuss both views and give your own opinion.'
  }

  useEffect(() => {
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
  }, [])

  useEffect(() => {
    localStorage.setItem(
      `exam-timer-${userID}`,
      timeRemaining.toString()
    )
  }, [timeRemaining, userID])

  useEffect(() => {
    const autoSave = setInterval(() => {
      setSaveStatus('Saving...')

      localStorage.setItem(`task1-${userID}`, task1Response)
      localStorage.setItem(`task2-${userID}`, task2Response)

      setTimeout(() => {
        setSaveStatus('Draft Saved')
      }, 1000)
    }, 15000)

    return () => clearInterval(autoSave)
  }, [task1Response, task2Response, userID])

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

  const submitExam = () => {
    const confirmed = window.confirm(
      `Submit Exam?\n\nTask 1: ${task1Words} words\nTask 2: ${task2Words} words\n\nYou will not be able to edit after submission.`
    )

    if (!confirmed) {
      return
    }

    console.log({
      task1Response,
      task2Response,
      userID
    })

    window.alert('Exam submitted successfully.')
  }

  return (
    <main className="exam-page">
      <header className="exam-header">
        <div>
          <h1>IELTS Writing</h1>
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

          {activeTask === 'task1' && (
            <div className="question-image">
              <img 
              src={task1Question.imageUrl} 
              alt="Question_chart" />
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
            onClick={submitExam}
            className="submit-button"
            style={{ background: accent }}
          >
            Submit
          </button>
        </div>
      </footer>
    </main>
  )
}

export default ExamPage