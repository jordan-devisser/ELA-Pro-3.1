import { Fragment, useState } from 'react'
import WelcomeBanner from '../../components/WelcomeBanner'
import './TeacherDashboard.css'

type TeacherTab = 'submissions' | 'students' | 'metrics'
type SubmissionStatus = 'Feedback Received' | 'Teacher Requested' | 'Teacher Validated'
type StudentTrend = 'up' | 'stable' | 'down'

interface TeacherSubmission {
  id: string
  date: string
  student: string
  type: string
  task1: number
  task2: number
  status: SubmissionStatus
  prompt: string
  response: string
}

interface TeacherStudent {
  name: string
  submissions: number
  averageBand: number
  lastActive: string
  trend: StudentTrend
}

interface TeacherDashboardProps {
  firstName: string
  userID: number
}

const students: TeacherStudent[] = [
  { name: 'Maya Okafor', submissions: 41, averageBand: 6.8, lastActive: '1h ago', trend: 'up' },
  { name: 'Seo-Yeon Park', submissions: 38, averageBand: 7.3, lastActive: '3h ago', trend: 'up' },
  { name: 'Ethan Reyes', submissions: 27, averageBand: 6.4, lastActive: '1d ago', trend: 'stable' },
  { name: 'Fatima Al-Hassan', submissions: 24, averageBand: 6.9, lastActive: '2d ago', trend: 'up' },
  { name: 'Carlos Mendez', submissions: 19, averageBand: 5.8, lastActive: '3d ago', trend: 'down' },
  { name: 'James Fitzgerald', submissions: 14, averageBand: 5.4, lastActive: '5d ago', trend: 'down' },
]

const submissions: TeacherSubmission[] = [
  {
    id: 'ELA-1048',
    date: '21 Oct 2026',
    student: 'Maya Okafor',
    type: 'Academic',
    task1: 7,
    task2: 7,
    status: 'Teacher Requested',
    prompt: 'The charts below show the changes in a town between 1990 and 2020.',
    response: 'The maps illustrate how the town changed over a thirty-year period. Overall, the area became more developed, with new housing and transport links.',
  },
  {
    id: 'ELA-1047',
    date: '20 Oct 2026',
    student: 'Seo-Yeon Park',
    type: 'Academic',
    task1: 7.5,
    task2: 8,
    status: 'Feedback Received',
    prompt: 'The graph shows the proportion of energy produced from renewable sources.',
    response: 'The graph compares renewable energy production across four countries. The figures increased in all regions, although the rate of growth varied.',
  },
  {
    id: 'ELA-1046',
    date: '19 Oct 2026',
    student: 'Ethan Reyes',
    type: 'General',
    task1: 6,
    task2: 6.5,
    status: 'Teacher Validated',
    prompt: 'Write a letter to a local council about improvements to a public space.',
    response: 'Dear Sir or Madam, I am writing to suggest several improvements to the park near our neighbourhood. It would benefit from better lighting and additional seating.',
  },
  {
    id: 'ELA-1045',
    date: '18 Oct 2026',
    student: 'Fatima Al-Hassan',
    type: 'Academic',
    task1: 7,
    task2: 7,
    status: 'Feedback Received',
    prompt: 'The table gives information about household spending in five countries.',
    response: 'The table presents the percentage of household income spent on food, housing and transport in five countries.',
  },
  {
    id: 'ELA-1044',
    date: '17 Oct 2026',
    student: 'Carlos Mendez',
    type: 'General',
    task1: 5.5,
    task2: 6,
    status: 'Teacher Requested',
    prompt: 'Some people prefer to work from home, while others prefer an office.',
    response: 'There are advantages to both ways of working. In my opinion, working in an office can make it easier to communicate with colleagues.',
  },
  {
    id: 'ELA-1043',
    date: '16 Oct 2026',
    student: 'James Fitzgerald',
    type: 'Academic',
    task1: 5.5,
    task2: 5.5,
    status: 'Feedback Received',
    prompt: 'The diagram shows the stages in the production of bottled water.',
    response: 'The diagram explains how water is collected, treated and prepared for sale in bottles.',
  },
]

const scoreClass = (score: number) =>
  score >= 7.5 ? 'band-score--excellent' : score >= 6 ? 'band-score--developing' : 'band-score--needs-work'

const teacherScoreClass = (score: number) =>
  score >= 7.5 ? 'teacher-score--high' : score >= 6 ? 'teacher-score--mid' : 'teacher-score--low'

const statusClass: Record<SubmissionStatus, string> = {
  'Feedback Received': 'submission-status--feedback',
  'Teacher Requested': 'submission-status--pending',
  'Teacher Validated': 'submission-status--feedback',
}

const trendLabel: Record<StudentTrend, string> = {
  up: 'Improving',
  stable: 'Stable',
  down: 'Needs support',
}

function TeacherDashboard({ firstName, userID }: TeacherDashboardProps) {
  const [activeTab, setActiveTab] = useState<TeacherTab>('submissions')
  const [studentFilter, setStudentFilter] = useState('All students')
  const [statusFilter, setStatusFilter] = useState('All statuses')
  const [expandedSubmission, setExpandedSubmission] = useState<string | null>(null)
  const [expandedStudent, setExpandedStudent] = useState<string | null>(null)

  const pendingReviews = submissions.filter(item => item.status === 'Teacher Requested').length
  const cohortAverage = 6.6
  const filteredSubmissions = submissions.filter(item =>
    (studentFilter === 'All students' || item.student === studentFilter) &&
    (statusFilter === 'All statuses' || item.status === statusFilter),
  )

  return (
    <main className="teacher-dashboard">
      <WelcomeBanner
        firstName={firstName}
        role="teacher"
        userID={userID}
        teacherSummary={{
          activeStudents: students.length,
          totalSubmissions: 14,
          averageBandScore: cohortAverage,
          pendingReviews,
        }}
      />

      <section className="teacher-stat-grid" aria-label="Teacher overview">
        <button
          type="button"
          className="teacher-stat-card teacher-stat-card--actionable"
          aria-label={`Show ${pendingReviews} disputed results needing review`}
          onClick={() => {
            setActiveTab('submissions')
            setStudentFilter('All students')
            setStatusFilter('Teacher Requested')
            setExpandedSubmission(null)
          }}
        >
          <span className="teacher-stat-icon teacher-stat-icon--alert" aria-hidden="true">⚑</span>
          <div>
            <p className="teacher-stat-label">Disputed Results</p>
            <p className="teacher-stat-value">{pendingReviews}</p>
            <p className="teacher-stat-note">{pendingReviews > 0 ? 'Needs review' : 'None pending'}</p>
          </div>
        </button>
        <article className="teacher-stat-card">
          <span className="teacher-stat-icon" aria-hidden="true">⚡</span>
          <div>
            <p className="teacher-stat-label">Avg Turnaround</p>
            <p className="teacher-stat-value">4.2h</p>
            <p className="teacher-stat-note">Last 30 days</p>
          </div>
        </article>
        <article className="teacher-stat-card">
          <span className="teacher-stat-icon" aria-hidden="true">↗</span>
          <div>
            <p className="teacher-stat-label">Students Improving</p>
            <p className="teacher-stat-value">4/6</p>
            <p className="teacher-stat-note">Band score trend</p>
          </div>
        </article>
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
              <select value={studentFilter} onChange={event => setStudentFilter(event.target.value)}>
                <option>All students</option>
                {students.map(student => <option key={student.name}>{student.name}</option>)}
              </select>
            </label>
            <label>
              <span className="teacher-visually-hidden">Filter by review status</span>
              <select value={statusFilter} onChange={event => setStatusFilter(event.target.value)}>
                <option>All statuses</option>
                {Object.keys(statusClass).map(status => <option key={status}>{status}</option>)}
              </select>
            </label>
            <span className="teacher-results-count">{filteredSubmissions.length} results</span>
          </div>
          <div className="exam-attempt-table-scroll">
            <table className="exam-attempt-table">
              <thead>
                <tr>
                  {['Date', 'Student', 'Type', 'Task 1', 'Task 2', 'Overall', 'Status', ''].map(label => (
                    <th key={label} scope="col">{label}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {filteredSubmissions.map((submission, index) => {
                  const overall = Math.round((submission.task1 * 0.33 + submission.task2 * 0.67) * 10) / 10
                  const expanded = expandedSubmission === submission.id
                  const detailsId = `${submission.id}-details`
                  const reviewMessage = submission.status === 'Teacher Requested'
                    ? 'This submission has been flagged for teacher review.'
                    : submission.status === 'Teacher Validated'
                      ? 'This submission has been reviewed and validated.'
                      : 'Automated feedback has been provided.'
                  return (
                    <Fragment key={submission.id}>
                      <tr
                        className={`attempt-row${expanded ? ' is-expanded' : ''}${index === filteredSubmissions.length - 1 && !expanded ? ' is-last' : ''}`}
                        onClick={() => setExpandedSubmission(expanded ? null : submission.id)}
                        onKeyDown={event => {
                          if (event.key === 'Enter' || event.key === ' ') {
                            event.preventDefault()
                            setExpandedSubmission(expanded ? null : submission.id)
                          }
                        }}
                        tabIndex={0}
                        aria-expanded={expanded}
                        aria-controls={detailsId}
                      >
                        <td>{submission.date}</td>
                        <td>{submission.student}</td>
                        <td>{submission.type}</td>
                        <td className={`band-score ${scoreClass(submission.task1)}`}>{submission.task1.toFixed(1)}</td>
                        <td className={`band-score ${scoreClass(submission.task2)}`}>{submission.task2.toFixed(1)}</td>
                        <td className={`band-score ${scoreClass(overall)}`}>{overall.toFixed(1)}</td>
                        <td>
                          <span className={`submission-status teacher-submission-status ${statusClass[submission.status]}`} role="status">
                            {submission.status}
                          </span>
                        </td>
                        <td className="attempt-expand-indicator" aria-hidden="true">{expanded ? '▲' : '▼'}</td>
                      </tr>
                      {expanded && (
                        <tr id={detailsId} className="attempt-details-row">
                          <td colSpan={8}>
                            <div className="attempt-detail-content">
                              <section className="attempt-task-details">
                                <div className="attempt-task-heading">
                                  <h3>Writing submission · {submission.type}</h3>
                                  <span>
                                    Overall score:{' '}
                                    <strong className={`band-score ${scoreClass(overall)}`}>{overall.toFixed(1)}</strong>
                                  </span>
                                </div>
                                <div className="attempt-task-writing-panel">
                                  <div>
                                    <h4>Writing prompt</h4>
                                    <p>{submission.prompt}</p>
                                  </div>
                                  <div className="attempt-task-writing-response">
                                    <h4>Student response</h4>
                                    <p>{submission.response}</p>
                                  </div>
                                </div>
                                <section className="attempt-task-result">
                                  <div className="attempt-task-result-heading">
                                    <h4>Review status</h4>
                                    <span className={`submission-status teacher-submission-status ${statusClass[submission.status]}`} role="status">
                                      {submission.status}
                                    </span>
                                  </div>
                                  <p className="attempt-task-result-meta">
                                    Task 1: {submission.task1.toFixed(1)} · Task 2: {submission.task2.toFixed(1)}
                                  </p>
                                  <p className="attempt-task-result-feedback">{reviewMessage}</p>
                                </section>
                              </section>
                            </div>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  )
                })}
                {filteredSubmissions.length === 0 && (
                  <tr>
                    <td className="attempt-empty-state" colSpan={8}>No submissions match these filters.</td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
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
            <table className="teacher-table teacher-students-table">
              <thead>
                <tr>
                  {['Student', 'Submissions', 'Avg Band', 'Trend', 'Last Active', ''].map(label => (
                    <th key={label} scope="col">{label}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {students.map(student => {
                  const expanded = expandedStudent === student.name
                  const recentSubmissions = submissions.filter(item => item.student === student.name)
                  return (
                    <Fragment key={student.name}>
                      <tr>
                        <td className="teacher-student-name">{student.name}</td>
                        <td>{student.submissions}</td>
                        <td className={teacherScoreClass(student.averageBand)}>{student.averageBand.toFixed(1)}</td>
                        <td>
                          <span className={`teacher-trend teacher-trend--${student.trend}`}>
                            {student.trend === 'up' ? '↑' : student.trend === 'down' ? '↓' : '→'} {trendLabel[student.trend]}
                          </span>
                        </td>
                        <td>{student.lastActive}</td>
                        <td>
                          <button
                            type="button"
                            className="teacher-expand-button"
                            aria-expanded={expanded}
                            aria-label={`${expanded ? 'Hide' : 'Show'} ${student.name}'s recent submissions`}
                            onClick={() => setExpandedStudent(expanded ? null : student.name)}
                          >
                            {expanded ? '▲' : '▼'}
                          </button>
                        </td>
                      </tr>
                      {expanded && (
                        <tr className="teacher-detail-row">
                          <td colSpan={6}>
                            <div className="teacher-student-detail">
                              <strong>Recent submissions</strong>
                              {recentSubmissions.length ? recentSubmissions.map(item => (
                                <p key={item.id}>
                                  <span>{item.date} · {item.type}</span>
                                  <span>{item.task1.toFixed(1)} / {item.task2.toFixed(1)} · {item.status}</span>
                                </p>
                              )) : <p>No recent submissions to display.</p>}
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
            <div className="teacher-chart teacher-distribution-chart">
              {[['5.0', 2], ['5.5', 4], ['6.0', 11], ['6.5', 18], ['7.0', 22], ['7.5', 14], ['8.0', 6], ['8.5', 2]].map(([band, count]) => (
                <div className="teacher-chart-column" key={band}>
                  <span>{count}</span>
                  <div style={{ height: `${(Number(count) / 22) * 80}px` }} />
                  <span>{band}</span>
                </div>
              ))}
            </div>
          </article>
          <article className="teacher-metric-card">
            <h2>Submissions Per Week</h2>
            <div className="teacher-chart teacher-weekly-chart">
              {[[8, 'J2'], [11, 'J9'], [9, 'J16'], [14, 'J23'], [12, 'J30'], [16, 'F6'], [18, 'F13'], [13, 'F20']].map(([count, week]) => (
                <div className="teacher-chart-column" key={week}>
                  <span>{count}</span>
                  <div style={{ height: `${(Number(count) / 18) * 80}px` }} />
                  <span>{week}</span>
                </div>
              ))}
            </div>
          </article>
          <article className="teacher-metric-card">
            <h2>Score by Student</h2>
            <div className="teacher-score-list">
              {students.map(student => (
                <div className="teacher-score-row" key={student.name}>
                  <span>{student.name.split(' ')[0]}</span>
                  <div className="teacher-progress-track">
                    <div
                      className={teacherScoreClass(student.averageBand)}
                      style={{ width: `${(student.averageBand / 9) * 100}%` }}
                    />
                  </div>
                  <strong className={teacherScoreClass(student.averageBand)}>{student.averageBand.toFixed(1)}</strong>
                </div>
              ))}
            </div>
          </article>
          <article className="teacher-metric-card">
            <h2>Task Type Breakdown</h2>
            <div className="teacher-task-breakdown">
              {[
                ['Task 1 — Academic', 38, 'teacher-progress--green'],
                ['Task 2 — Academic', 72, 'teacher-progress--blue'],
                ['Task 1 — General', 21, 'teacher-progress--mint'],
                ['Task 2 — General', 32, 'teacher-progress--light'],
              ].map(([label, count, color]) => (
                <div className="teacher-task-row" key={label}>
                  <div><span>{label}</span><span>{count}</span></div>
                  <div className="teacher-progress-track">
                    <div className={String(color)} style={{ width: `${(Number(count) / 72) * 100}%` }} />
                  </div>
                </div>
              ))}
            </div>
          </article>
        </section>
      )}
    </main>
  )
}

export default TeacherDashboard
