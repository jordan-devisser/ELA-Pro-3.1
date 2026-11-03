import type { ReactNode } from 'react'
import type {
  Reviewer,
  SubmissionDetail as SubmissionDetailData,
  SubmissionTaskDetail,
} from '../features/student/useSubmissionHistory'

interface SubmissionDetailProps {
  detail: SubmissionDetailData
  responseLabel?: string
  showCriteria?: boolean
  renderTaskFooter?: (task: SubmissionTaskDetail) => ReactNode
}

const bandScoreClass = (score: number) =>
  score >= 7.5
    ? 'band-score--excellent'
    : score >= 7
      ? 'band-score--strong'
      : score >= 6
        ? 'band-score--developing'
        : 'band-score--needs-work'

const formatBand = (score: number | null) =>
  typeof score === 'number' ? score.toFixed(1) : '—'

const formatLabel = (value: string) =>
  value.replaceAll('_', ' ').replace(/\b\w/g, character => character.toUpperCase())

const formatDate = (date: string | null) =>
  date
    ? new Date(date).toLocaleDateString('en-AU', {
        day: 'numeric',
        month: 'short',
        year: 'numeric',
      })
    : '—'

const formatTaskResultMeta = (graderType: string, reviewedBy: Reviewer | null, gradedAt: string) => {
  const gradedBy = graderType === 'human'
    ? reviewedBy
      ? `Teacher Reviewed by ${reviewedBy.first_name} ${reviewedBy.last_name}`
      : 'Teacher Reviewed'
    : 'AI Graded'

  return `${gradedBy} · ${formatDate(gradedAt)}`
}

function SubmissionDetail({
  detail,
  responseLabel = 'Your response',
  showCriteria = true,
  renderTaskFooter,
}: SubmissionDetailProps) {
  const tasks = [detail.task_1, detail.task_2]

  return (
    <div className="attempt-detail-content">
      {tasks.map(task => (
        <section
          key={task.response_id}
          className="attempt-task-details"
        >
          <div className="attempt-task-heading">
            <h3>{task.task_type_name || `Task ${task.task_number}`}</h3>
            <span>
              Score:{' '}
              <strong className={`band-score ${typeof task.overall_band === 'number' ? bandScoreClass(task.overall_band) : ''}`}>
                {formatBand(task.overall_band)}
              </strong>
            </span>
          </div>
          <div className="attempt-task-writing-panel">
            <div>
              <h4>Prompt</h4>
              <p>{task.instruction}</p>
              {task.image_url && (
                <img
                  className="attempt-task-image"
                  src={task.image_url}
                  alt={`${task.task_type_name} prompt`}
                />
              )}
            </div>
            <div className="attempt-task-writing-response">
              <h4>{responseLabel} · {task.word_count} words (minimum {task.min_words})</h4>
              <p>{task.response_text}</p>
            </div>
          </div>
          {task.result && (
            <section className="attempt-task-result">
              <div className="attempt-task-result-heading">
                <h4>Results · Revision {task.result.revision}</h4>
                <span className={`band-score ${bandScoreClass(task.result.overall_band)}`}>
                  Band {task.result.overall_band.toFixed(1)}
                </span>
              </div>
              <p className="attempt-task-result-meta">
                {formatTaskResultMeta(
                  task.result.grader_type,
                  task.result.reviewed_by,
                  task.result.graded_at,
                )}
              </p>
              {task.result.feedback_summary && (
                <p className="attempt-task-result-feedback">{task.result.feedback_summary}</p>
              )}
              {showCriteria && task.result.criteria.length > 0 && (
                <div className="attempt-task-criteria-panel">
                  <h4>Criteria and feedback</h4>
                  <ul className="attempt-task-criteria">
                    {task.result.criteria.map(criterion => (
                      <li key={criterion.criterion}>
                        <div className="attempt-criterion-heading">
                          <strong>{criterion.name || formatLabel(criterion.criterion)}</strong>
                          <span className={`band-score ${bandScoreClass(criterion.band)}`}>
                            {criterion.band.toFixed(1)}
                          </span>
                        </div>
                        {criterion.comment && <p>{criterion.comment}</p>}
                        {criterion.annotations.map((annotation, annotationIndex) => (
                          <blockquote
                            className="attempt-criterion-annotation"
                            key={`${annotation.start_offset}-${annotation.end_offset}-${annotationIndex}`}
                          >
                            <p>“{annotation.quoted_text}”</p>
                            <footer>{annotation.feedback}</footer>
                          </blockquote>
                        ))}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </section>
          )}
          {!task.result && !renderTaskFooter && (
            <p role="status">Grading results are not available yet.</p>
          )}
          {renderTaskFooter?.(task)}
        </section>
      ))}
    </div>
  )
}

export default SubmissionDetail
