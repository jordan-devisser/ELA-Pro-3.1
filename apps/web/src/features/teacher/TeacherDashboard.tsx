import { Fragment, useState } from 'react'
import WelcomeBanner from '../../components/WelcomeBanner'
import SubmissionDetail from '../../components/SubmissionDetail'
import type {
  SubmissionDetail as SubmissionDetailData,
  SubmissionGradingState,
  SubmissionTaskDetail,
} from '../student/useSubmissionHistory'
import './TeacherDashboard.css'

type TeacherTab = 'submissions' | 'students' | 'metrics'
type SubmissionStatus = 'Feedback Received' | 'Teacher Requested' | 'Teacher Validated'
type StudentTrend = 'up' | 'stable' | 'down'

interface TeacherSubmission {
  id: string
  date: string
  student: string
  type: 'Academic' | 'General'
  task1: number
  task2: number
  status: SubmissionStatus
  task1Prompt: string
  task1Response: string
  task1Feedback: string
  task2Prompt: string
  task2Response: string
  task2Feedback: string
}

interface TeacherFeedbackDraft {
  score: string
  feedback: string
}

interface EditingTask {
  submissionId: string
  taskNumber: 1 | 2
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
    task1Prompt: 'The maps show the changes in a town between 1990 and 2020. Summarise the main features and make comparisons where relevant.',
    task1Response: 'The maps illustrate how the town changed over a thirty-year period. Overall, the area became more developed, with new housing and transport links.',
    task1Feedback: 'The overview is clear. Include more specific comparisons between the changes shown on each map.',
    task2Prompt: 'Some people think that governments should invest more in public transport than in roads. Discuss both views and give your opinion.',
    task2Response: 'Investment in public transport can reduce congestion and pollution, while roads remain important for freight and regional communities. In my view, governments should prioritise reliable public transport while maintaining essential roads.',
    task2Feedback: 'Your position is clear. Develop each supporting point with a more specific example.',
  },
  {
    id: 'ELA-1047',
    date: '20 Oct 2026',
    student: 'Seo-Yeon Park',
    type: 'Academic',
    task1: 7.5,
    task2: 8,
    status: 'Feedback Received',
    task1Prompt: 'The graph shows the proportion of energy produced from renewable sources in four countries. Summarise the main features and make comparisons.',
    task1Response: 'The graph compares renewable energy production across four countries. The figures increased in all regions, although the rate of growth varied.',
    task1Feedback: 'The main trend is identified. Include key figures to support the comparisons.',
    task2Prompt: 'Many people now choose to work remotely rather than travel to an office. Do the advantages of this trend outweigh the disadvantages?',
    task2Response: 'Remote work saves commuting time and can improve flexibility, but it may make collaboration more difficult. I believe its advantages outweigh the disadvantages when teams make time for regular communication.',
    task2Feedback: 'The response addresses both sides. Explain more fully why the advantages outweigh the disadvantages.',
  },
  {
    id: 'ELA-1046',
    date: '19 Oct 2026',
    student: 'Ethan Reyes',
    type: 'General',
    task1: 6,
    task2: 6.5,
    status: 'Teacher Validated',
    task1Prompt: 'You would like your local council to improve a public space. Write a letter explaining what changes you recommend and why they would benefit the community.',
    task1Response: 'Dear Sir or Madam, I am writing to suggest several improvements to the park near our neighbourhood. It would benefit from better lighting and additional seating.',
    task1Feedback: 'The purpose is clear. Add more detail about how the suggested changes would help local residents.',
    task2Prompt: 'Some people believe that cities should have more green spaces, while others think the land should be used for housing. Discuss both views and give your opinion.',
    task2Response: 'Green spaces give residents places to exercise and relax, whereas housing is needed as cities grow. I believe urban planning should provide both by building housing efficiently and protecting accessible parks.',
    task2Feedback: 'A balanced response with a clear opinion. Support the proposed compromise with specific examples.',
  },
  {
    id: 'ELA-1045',
    date: '18 Oct 2026',
    student: 'Fatima Al-Hassan',
    type: 'Academic',
    task1: 7,
    task2: 7,
    status: 'Feedback Received',
    task1Prompt: 'The table gives information about household spending on food, housing and transport in five countries. Summarise the main features and make comparisons.',
    task1Response: 'The table presents the percentage of household income spent on food, housing and transport in five countries.',
    task1Feedback: 'Summarise the main comparisons and use figures from the table to support them.',
    task2Prompt: 'Some people think that children should learn practical skills at school in addition to academic subjects. To what extent do you agree or disagree?',
    task2Response: 'Practical skills such as budgeting and communication are useful throughout life. Schools already have demanding academic programmes, but I believe practical lessons can complement these subjects and prepare students for adulthood.',
    task2Feedback: 'The position is clear. Add examples to develop your reasons.',
  },
  {
    id: 'ELA-1044',
    date: '17 Oct 2026',
    student: 'Carlos Mendez',
    type: 'General',
    task1: 5.5,
    task2: 6,
    status: 'Teacher Requested',
    task1Prompt: 'You recently bought an item from a shop and discovered a problem with it. Write a letter to the shop manager explaining the problem and what you would like them to do.',
    task1Response: 'Dear Manager, I bought a desk lamp from your shop last week, but the switch stopped working after two days. I would be grateful if you could replace it or arrange a refund.',
    task1Feedback: 'The issue and requested action are clear. Include the purchase date or order details.',
    task2Prompt: 'Some people prefer to work from home, while others prefer an office. Discuss both views and give your opinion.',
    task2Response: 'Working from home can be convenient and quiet, while an office helps colleagues communicate and share ideas. In my opinion, a combination of both arrangements offers the best balance.',
    task2Feedback: 'Both views are mentioned. Develop the reasons behind your preferred arrangement.',
  },
  {
    id: 'ELA-1043',
    date: '16 Oct 2026',
    student: 'James Fitzgerald',
    type: 'Academic',
    task1: 5.5,
    task2: 5.5,
    status: 'Feedback Received',
    task1Prompt: 'The diagram shows the stages in the production of bottled water. Describe the process by selecting and reporting the main features.',
    task1Response: 'The diagram explains how water is collected, treated and prepared for sale in bottles.',
    task1Feedback: 'The process is introduced clearly. Describe each stage in sequence and include key details.',
    task2Prompt: 'Some people believe that individuals should reduce plastic use, while others think governments and businesses should lead this effort. Discuss both views and give your opinion.',
    task2Response: 'Individuals can make a difference by reusing bags and bottles, but widespread change requires accessible alternatives. Governments and businesses should lead by reducing unnecessary packaging, with individuals supporting these efforts through their choices.',
    task2Feedback: 'The response gives a clear position. Add a specific example to support the proposed actions.',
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

const getSubmissionTaskDetails = (submission: TeacherSubmission): SubmissionDetailData => {
  const overallBand = Math.round((submission.task1 * 0.33 + submission.task2 * 0.67) * 10) / 10
  const submissionId = Number(submission.id.replace('ELA-', ''))
  const gradingState: SubmissionGradingState = submission.status === 'Teacher Validated'
    ? 'human_reviewed'
    : submission.status === 'Teacher Requested'
      ? 'pending'
      : 'ai_graded'
  const startedAt = new Date(submission.date).toISOString()

  const makeTaskDetail = (
    taskNumber: 1 | 2,
    overallTaskBand: number,
    instruction: string,
    responseText: string,
    feedback: string,
  ): SubmissionTaskDetail => ({
    response_id: submissionId * 10 + taskNumber,
    task_id: submissionId * 10 + taskNumber,
    task_type_id: taskNumber,
    task_type_name: `${submission.type} Task ${taskNumber}`,
    task_number: taskNumber,
    word_count: responseText.trim().split(/\s+/).filter(Boolean).length,
    grading_state: gradingState,
    overall_band: overallTaskBand,
    criteria: null,
    instruction,
    image_url: null,
    min_words: taskNumber === 1 ? 150 : 250,
    response_text: responseText,
    result: {
      revision: 1,
      grader_type: 'ai',
      reviewed_by: null,
      graded_at: startedAt,
      overall_band: overallTaskBand,
      feedback_summary: feedback,
      criteria: [],
    },
  })

  return {
    submission_id: submissionId,
    exam_type: submission.type === 'Academic' ? 'academic' : 'general',
    started_at: startedAt,
    submitted_at: startedAt,
    grading_state: gradingState,
    overall_band: overallBand,
    task_1: makeTaskDetail(
      1,
      submission.task1,
      submission.task1Prompt,
      submission.task1Response,
      submission.task1Feedback,
    ),
    task_2: makeTaskDetail(
      2,
      submission.task2,
      submission.task2Prompt,
      submission.task2Response,
      submission.task2Feedback,
    ),
  }
}

function TeacherDashboard({ firstName, userID }: TeacherDashboardProps) {
  const [activeTab, setActiveTab] = useState<TeacherTab>('submissions')
  const [studentFilter, setStudentFilter] = useState('All students')
  const [statusFilter, setStatusFilter] = useState('All statuses')
  const [expandedSubmission, setExpandedSubmission] = useState<string | null>(null)
  const [expandedStudent, setExpandedStudent] = useState<string | null>(null)
  const [editingTask, setEditingTask] = useState<EditingTask | null>(null)
  const [feedbackDraft, setFeedbackDraft] = useState<TeacherFeedbackDraft | null>(null)

  const startEditingFeedback = (submission: TeacherSubmission, taskNumber: 1 | 2) => {
    setEditingTask({ submissionId: submission.id, taskNumber })
    setFeedbackDraft({
      score: taskNumber === 1 ? submission.task1.toString() : submission.task2.toString(),
      feedback: taskNumber === 1 ? submission.task1Feedback : submission.task2Feedback,
    })
  }

  const cancelEditingFeedback = () => {
    setEditingTask(null)
    setFeedbackDraft(null)
  }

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
                            
                            <SubmissionDetail
                              detail={getSubmissionTaskDetails(submission)}
                              responseLabel="Student response"
                              renderTaskFooter={task => {
                                const taskNumber = task.task_number === 1 ? 1 : 2
                                const scoreFloor = task.overall_band ?? 0
                                const isEditing = editingTask?.submissionId === submission.id
                                  && editingTask.taskNumber === taskNumber

                                return (
                                  <div className={`teacher-task-feedback-editor${isEditing ? ' is-editing' : ''}`}>
                                    {isEditing && feedbackDraft ? (
                                      <>
                                        <label>
                                          Score
                                          <input
                                            type="number"
                                            min={scoreFloor}
                                            max="9"
                                            step="0.5"
                                            value={feedbackDraft.score}
                                            onChange={event => {
                                              const enteredScore = Number(event.target.value)
                                              const score = event.target.value === '' || !Number.isFinite(enteredScore)
                                                ? scoreFloor
                                                : Math.max(scoreFloor, enteredScore)
                                              setFeedbackDraft(current => current
                                                ? { ...current, score: score.toString() }
                                                : current)
                                            }}
                                          />
                                        </label>
                                        <label>
                                          Feedback
                                          <textarea
                                            rows={4}
                                            value={feedbackDraft.feedback}
                                            onChange={event => setFeedbackDraft(current => current
                                              ? { ...current, feedback: event.target.value }
                                              : current)}
                                          />
                                        </label>
                                        <div className="teacher-task-feedback-actions">
                                          <button
                                            type="button"
                                            className="teacher-edit-feedback-button"
                                            onClick={() => window.alert('The save function is not yet functional')}
                                          >
                                            Save
                                          </button>
                                          <button
                                            type="button"
                                            className="teacher-cancel-feedback-button"
                                            onClick={cancelEditingFeedback}
                                          >
                                            Cancel
                                          </button>
                                        </div>
                                      </>
                                    ) : (
                                      <button
                                        type="button"
                                        className="teacher-edit-feedback-button"
                                        disabled={
                                          submission.status !== 'Teacher Requested'
                                          || editingTask?.submissionId === submission.id
                                        }
                                        onClick={() => startEditingFeedback(submission, taskNumber)}
                                      >
                                        Edit Feedback
                                      </button>
                                    )}
                                  </div>
                                )
                              }}
                            />
                            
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
