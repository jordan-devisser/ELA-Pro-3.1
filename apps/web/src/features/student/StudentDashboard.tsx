import { Fragment, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import WelcomeBanner from '../../components/WelcomeBanner'
import ScoreTrend, { type CriterionKey, type TrendAttempt } from '../../components/ScoreTrend'

interface StudentDashboardProps {
  firstName: string
  userID: number
}

const bandScoreClass = (score: number) =>
  score >= 7.5
    ? 'band-score--excellent'
    : score >= 7
      ? 'band-score--strong'
      : score >= 6
        ? 'band-score--developing'
        : 'band-score--needs-work'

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

  const task1CriteriaFeedback: Record<CriterionKey, string> = {
    taskResponse: 'The response addresses the task; develop key points with more specific support.',
    coherenceCohesion: 'Ideas are organised clearly; make links between points more natural.',
    lexicalResource: 'Vocabulary is relevant; aim for more precise and varied word choice.',
    grammaticalRange: 'Sentence structures are clear; check accuracy in more complex clauses.',
  }
  const task2CriteriaFeedback: Record<CriterionKey, string> = {
    taskResponse: 'The position is clear; extend explanations to fully support each main idea.',
    coherenceCohesion: 'Paragraphs follow a logical order; use transitions consistently.',
    lexicalResource: 'Word choice communicates the ideas; use a broader range of precise terms.',
    grammaticalRange: 'There is some sentence variety; review agreement and punctuation.',
  }

  const trendPoints: TrendAttempt[] = [
    {
      id: '1',
      date: '2026-09-01',
      examType: 'Academic',
      overallScore: 6.5,
      overallFeedback: 'You address the prompts, but ideas need clearer development and more accurate sentence control.',
      task1: {
        score: 6.0,
        prompt: 'Summarise the information in the chart, highlighting the main trends and comparisons.',
        response: 'The chart compares daily internet use in two age groups over the period shown. Overall, use became more common, and the younger group remained ahead throughout. At the beginning, nearly nine in ten younger people used the internet every day, compared with about half of those aged 65 and over. The younger group rose gradually and finished close to full participation. Older adults also increased their use, with the sharpest growth occurring in the middle of the period. By the final year, the gap between the groups had narrowed, although it was still substantial. In summary, daily internet use increased for both groups, especially among older people, while younger users continued to record the highest figures.',
        criteria: { taskResponse: 6, coherenceCohesion: 6, lexicalResource: 6, grammaticalRange: 6 },
        criteriaFeedback: task1CriteriaFeedback,
      },
      task2: {
        score: 6.5,
        prompt: 'Some people believe schools should teach practical skills alongside academic subjects. To what extent do you agree?',
        response: 'Practical skills are useful because students need to manage money, communicate at work, and solve everyday problems. Schools can teach these abilities through projects and short lessons without removing important academic subjects. For example, a budgeting exercise can help students apply mathematics while also preparing them to make informed financial decisions. Academic subjects remain equally valuable. Science, history, and language develop knowledge, reasoning, and communication that students need for further study and many careers. A curriculum focused only on immediate practical tasks might leave learners without the foundations to adapt when technology and workplaces change. Some people argue that families should teach life skills at home. However, not every student has access to the same guidance, so schools can help ensure that everyone learns essential skills. In my view, schools should balance practical and academic learning. This approach prepares students for daily responsibilities while preserving the broad knowledge that supports lifelong learning.',
        criteria: { taskResponse: 7, coherenceCohesion: 7, lexicalResource: 6, grammaticalRange: 7 },
        criteriaFeedback: task2CriteriaFeedback,
      },
    },
    {
      id: '2',
      date: '2026-09-08',
      examType: 'General',
      overallScore: 7.0,
      overallFeedback: 'Your response is well structured and relevant. More specific support would strengthen the main ideas.',
      task1: {
        score: 6.5,
        prompt: 'Write a letter to your landlord explaining why you cannot pay your rent on time and when you can pay.',
        response: 'Dear Mr Brown, I am writing to let you know that I will be unable to pay my rent by the usual date this month. My employer has delayed processing payroll after changing its accounting system, and my salary has not yet reached my bank account. I expect the payment to arrive by next Wednesday. As soon as it does, I will transfer the full rent amount and send you confirmation. I am sorry for the delay and understand that timely rent payments are important. I have checked with my manager, who confirmed the revised pay date, and I will contact you immediately if anything changes. To avoid this problem in future, I am setting aside part of each paycheque in a separate account. Thank you for your understanding. Please let me know if you need any further information. Yours sincerely, Alex',
        criteria: { taskResponse: 7, coherenceCohesion: 7, lexicalResource: 7, grammaticalRange: 6 },
        criteriaFeedback: task1CriteriaFeedback,
      },
      task2: {
        score: 7.0,
        prompt: 'Some people believe schools should teach practical skills alongside academic subjects. To what extent do you agree?',
        response: 'Practical abilities like cooking, budgeting, and communication help young people manage their daily lives. Including these topics in school can be valuable, especially for students who do not learn them at home. Lessons could use realistic activities, such as planning a weekly budget or writing a professional email, so students practise skills they will soon need. However, schools also have a responsibility to teach academic subjects. Mathematics, science, and languages help students understand the world and qualify for further education. If practical training replaced too much classroom learning, students might have fewer choices later in life. Parents and community groups can also teach useful everyday abilities, but the quality of that support varies between families. Schools can offer a fair starting point by including a small number of practical lessons in an already balanced curriculum. In my opinion, both forms of education matter. Practical skills improve confidence and independence, while academic subjects build knowledge and keep future opportunities open. Schools should combine them rather than choose one over the other.',
        criteria: { taskResponse: 7, coherenceCohesion: 7, lexicalResource: 7, grammaticalRange: 7 },
        criteriaFeedback: task2CriteriaFeedback,
      },
    },
  ]
  const sortedAttempts = [...trendPoints].sort((a, b) =>
    b.date.localeCompare(a.date),
  )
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
      <WelcomeBanner
        firstName={firstName}
        role="student"
        userID={userID}
      />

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
                  {sortedAttempts.length === 0 && (
                    <tr>
                      <td className="attempt-empty-state" colSpan={8}>
                        No historic submissions available.
                      </td>
                    </tr>
                  )}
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
                          <td className={`band-score ${bandScoreClass(attempt.task1.score)}`}>{attempt.task1.score.toFixed(1)}</td>
                          <td className={`band-score ${bandScoreClass(attempt.task2.score)}`}>{attempt.task2.score.toFixed(1)}</td>
                          <td className={`band-score ${bandScoreClass(attempt.overallScore)}`}>{attempt.overallScore.toFixed(1)}</td>
                          <td>Completed</td>
                          <td className="attempt-expand-indicator" aria-hidden="true">{isExpanded ? '▲' : '▼'}</td>
                        </tr>
                        {isExpanded && (
                          <tr id={detailsId} className="attempt-details-row">
                            <td colSpan={8}>
                              <div className="attempt-detail-content">
                                <section className="attempt-overall-feedback">
                                  <h3>Overall feedback</h3>
                                  <p>{attempt.overallFeedback}</p>
                                </section>
                                {[
                                  { label: 'Task 1', task: attempt.task1 },
                                  { label: 'Task 2', task: attempt.task2 },
                                ].map(({ label, task }) => (
                                  <section key={label} className="attempt-task-details">
                                    <div className="attempt-task-heading">
                                      <h3>{label}</h3>
                                      <span>Score: <strong className={`band-score ${bandScoreClass(task.score)}`}>{task.score.toFixed(1)}</strong></span>
                                    </div>
                                    <div className="attempt-task-writing-panel">
                                      <div>
                                        <h4>Prompt</h4>
                                        <p>{task.prompt}</p>
                                      </div>
                                      <div className="attempt-task-writing-response">
                                        <h4>Your response</h4>
                                        <p>{task.response}</p>
                                      </div>
                                    </div>
                                    <div className="attempt-task-criteria-panel">
                                      <h4>Criteria and feedback</h4>
                                      <ul className="attempt-task-criteria">
                                        {criteriaLabels.map(([key, label]) => (
                                          <li key={key}>
                                            <div className="attempt-criterion-heading">
                                              <strong>{label}</strong>
                                              <span className={`band-score ${bandScoreClass(task.criteria[key])}`}>{task.criteria[key]}</span>
                                            </div>
                                            <p>{task.criteriaFeedback[key]}</p>
                                          </li>
                                        ))}
                                      </ul>
                                    </div>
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
