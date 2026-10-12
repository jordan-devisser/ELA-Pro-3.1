import { Fragment, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import WelcomeBanner from '../../components/WelcomeBanner'
import ScoreTrend, { type TrendAttempt } from '../../components/ScoreTrend'

interface StudentDashboardProps {
  firstName: string
  userID: number
}

function StudentDashboard({ firstName, userID }: StudentDashboardProps) {
  const navigate = useNavigate()
  const accent = '#2563EB'
  const [expandedRow, setExpandedRow] = useState<string | null>(null)
  
  const onStartExam = () => {
    navigate('exam')
  }

  const requestReview = () => {
    window.alert('Requesting teacher review is not available yet.')
  }

  const toggleAttemptRow = (rowId: string) => {
    setExpandedRow(current => current === rowId ? null : rowId)
  }

  {/* ALL THIS FROM 29-140 will likely get deleted once add API/backend*/}
  const trendPoints: TrendAttempt[] = [
    {
      id: 'attempt-1',
      date: '2026-09-01',
      examType: 'Academic',
      task1: {
        score: 6.0,
        criteria: {
          taskResponse: 6.0,
          coherenceCohesion: 6.5,
          lexicalResource: 6.0,
          grammaticalRange: 6.0,
        },
      },
      task2: {
        score: 6.5,
        criteria: {
          taskResponse: 6.5,
          coherenceCohesion: 6.5,
          lexicalResource: 6.0,
          grammaticalRange: 6.5,
        },
      },
    },
    {
      id: 'attempt-2',
      date: '2026-09-08',
      examType: 'General',
      task1: {
        score: 6.5,
        criteria: {
          taskResponse: 6.5,
          coherenceCohesion: 6.5,
          lexicalResource: 6.5,
          grammaticalRange: 6.0,
        },
      },
      task2: {
        score: 7.0,
        criteria: {
          taskResponse: 7.0,
          coherenceCohesion: 7.0,
          lexicalResource: 6.5,
          grammaticalRange: 7.0,
        },
      },
    },
    {
      id: 'attempt-3',
      date: '2026-09-15',
      examType: 'Academic',
      task1: {
        score: 7.0,
        criteria: {
          taskResponse: 7.0,
          coherenceCohesion: 7.0,
          lexicalResource: 7.0,
          grammaticalRange: 6.5,
        },
      },
      task2: {
        score: 7.5,
        criteria: {
          taskResponse: 7.5,
          coherenceCohesion: 7.5,
          lexicalResource: 7.0,
          grammaticalRange: 7.5,
        },
      },
    },
    {
      id: 'attempt-4',
      date: '2026-09-22',
      examType: 'General',
      task1: {
        score: 6.5,
        criteria: {
          taskResponse: 6.5,
          coherenceCohesion: 6.0,
          lexicalResource: 6.5,
          grammaticalRange: 6.5,
        },
      },
      task2: {
        score: 7.0,
        criteria: {
          taskResponse: 7.0,
          coherenceCohesion: 7.0,
          lexicalResource: 7.0,
          grammaticalRange: 6.5,
        },
      },
    },
  ]
  const sortedAttempts = [...trendPoints].sort((a, b) =>
    b.date.localeCompare(a.date),
  )
  const overallScore = (task1: number, task2: number) =>
    (task1 * 0.33 + task2 * 0.67).toFixed(1)
  const formatAttemptDate = (date: string) =>
    new Date(`${date}T00:00:00`).toLocaleDateString('en-AU', {
      day: 'numeric',
      month: 'short',
      year: 'numeric',
    })
  const criteriaLabels = [
    ['taskResponse', 'Task Response'],
    ['coherenceCohesion', 'Coherence & Cohesion'],
    ['lexicalResource', 'Lexical Resource'],
    ['grammaticalRange', 'Grammar'],
  ] as const

  return (
    <main className="student-dashboard">
      {/* Call welcome banner component for student*/}
      <WelcomeBanner firstName={firstName} role="student" userID={userID} />

      {/* Past Submissions + Start Exam button */}
      <div className="student-dashboard-header">
        <h2 className="past-submissions-heading">Past Submissions</h2>
        <button
          onClick={onStartExam}
          className="start-exam-button"
          style={{ background: accent }}
        >
          <span>✏️</span> Start New Exam
        </button>
      </div>

      {/* Past Submissions */}
        <div className="student-history">
          {/* Exam attempt table */}
          <div className="exam-attempts-card">
            <div className="exam-attempt-table-scroll">
              <table className="exam-attempt-table">
                <thead>
                  <tr>
                    {['Date', 'ID', 'Type', 'Task 1', 'Task 2', 'Overall', 'Status'].map(h => (
                      <th key={h} scope="col">{h}</th>
                    ))}
                    <th scope="col" aria-label="Expand attempt" />
                  </tr>
                </thead>
                <tbody>
                  {sortedAttempts.map((attempt, index) => {
                    const isExpanded = expandedRow === attempt.id
                    const detailsId = `${attempt.id}-details`
                    const isLast = index === sortedAttempts.length - 1

                    return (
                      <Fragment key={attempt.id}>
                        <tr
                          className={`attempt-row${isExpanded ? ' is-expanded' : ''}${isLast && !isExpanded ? ' is-last' : ''}`}
                          onClick={() => toggleAttemptRow(attempt.id)}
                          onKeyDown={event => {
                            if (event.key === 'Enter' || event.key === ' ') {
                              event.preventDefault()
                              toggleAttemptRow(attempt.id)
                            }
                          }}
                          tabIndex={0}
                          aria-expanded={isExpanded}
                          aria-controls={detailsId}
                        >
                          <td>{formatAttemptDate(attempt.date)}</td>
                          <td>{attempt.id}</td>
                          <td>{attempt.examType}</td>
                          <td>{attempt.task1.score.toFixed(1)}</td>
                          <td>{attempt.task2.score.toFixed(1)}</td>
                          <td>{overallScore(attempt.task1.score, attempt.task2.score)}</td>
                          <td>Completed</td>
                          <td className="attempt-expand-indicator" aria-hidden="true">{isExpanded ? '▲' : '▼'}</td>
                        </tr>
                        {isExpanded && (
                          <tr id={detailsId} className="attempt-details-row">
                            <td colSpan={8}>
                              <div className="attempt-criteria-grid">
                                {[
                                  { label: 'Task 1', scores: attempt.task1 },
                                  { label: 'Task 2', scores: attempt.task2 },
                                ].map(task => (
                                  <section key={task.label}>
                                    <h3>{task.label} criteria</h3>
                                    <dl>
                                      {criteriaLabels.map(([key, label]) => (
                                        <div key={key}>
                                          <dt>{label}</dt>
                                          <dd>{task.scores.criteria[key].toFixed(1)}</dd>
                                        </div>
                                      ))}
                                    </dl>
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

      {/* Score Trend Chart */}
      <div className="score-trend-card">
        <ScoreTrend points={trendPoints} />
      </div>
    </main>
  )
}    

export default StudentDashboard
