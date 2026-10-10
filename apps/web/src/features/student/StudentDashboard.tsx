import { Fragment, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import WelcomeBanner from '../../components/WelcomeBanner'

interface StudentDashboardProps {
  firstName: string
  userID: number
}

function StudentDashboard({ firstName, userID }: StudentDashboardProps) {
  const navigate = useNavigate()
  const accent = '#2563EB'
  const [expandedRow, setExpandedRow] = useState<number | null>(null)
  const placeholderAttempts = [1, 2]
  
  const onStartExam = () => {
    navigate('exam')
  }

  const requestReview = () => {
    window.alert('Requesting teacher review is not available yet.')
  }

  const toggleAttemptRow = (rowId: number) => {
    setExpandedRow(current => current === rowId ? null : rowId)
  }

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
                  {placeholderAttempts.map((rowId, index) => {
                    const isExpanded = expandedRow === rowId
                    const detailsId = `attempt-${rowId}-details`
                    const isLast = index === placeholderAttempts.length - 1

                    return (
                      <Fragment key={`attempt-${rowId}`}>
                        {/* MAKE SURE THIS IS ALL FORMATTED CORRECTLY AND USES API'S/SQL QUERY TO RETRIEVE AND SORT TABLE RESULTS */}
                        <tr
                          className={`attempt-row${isExpanded ? ' is-expanded' : ''}${isLast && !isExpanded ? ' is-last' : ''}`}
                          onClick={() => toggleAttemptRow(rowId)}
                          onKeyDown={event => {
                            if (event.key === 'Enter' || event.key === ' ') {
                              event.preventDefault()
                              toggleAttemptRow(rowId)
                            }
                          }}
                          tabIndex={0}
                          aria-expanded={isExpanded}
                          aria-controls={detailsId}
                        >
                          <td>null</td>
                          <td>0</td>
                          <td>null</td>
                          <td>0</td>
                          <td>0</td>
                          <td>0</td>
                          <td>null</td>
                          <td className="attempt-expand-indicator" aria-hidden="true">{isExpanded ? '▲' : '▼'}</td>
                        </tr>
                        {isExpanded && (
                          <tr id={detailsId} className="attempt-details-row">
                            <td colSpan={8}>No further feedback available yet
                              {/* Review button — bottom-left */}
                              <div className="review-button-container">
                                <button
                                    onClick={requestReview}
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
    </main>
  )
}

export default StudentDashboard
