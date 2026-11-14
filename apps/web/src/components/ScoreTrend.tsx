import { useEffect, useRef, useState } from 'react'
import './ScoreTrend.css'

export type CriterionKey =
  | 'taskResponse'
  | 'coherenceCohesion'
  | 'lexicalResource'
  | 'grammaticalRange'
type ExamType = 'Academic' | 'General'
type Comparison = 'overall' | 'tasks' | 'criteria'
type Timeframe = 'last10' | 'last20' | 'all' | 'custom'

interface TaskScores {
  score: number
  criteria: Record<CriterionKey, number> | null
}

export interface TrendAttempt {
  id: string
  date: string
  examType: ExamType
  overallScore: number
  task1: TaskScores
  task2: TaskScores
}

interface TrendPoint {
  id: string
  date: string
  values: Record<string, number>
}

interface TrendSeries {
  key: string
  label: string
  color: string
}

interface ScoreTrendProps {
  points: TrendAttempt[]
  showCriteria?: boolean
  freeTier?: boolean
}

const criteria: { key: CriterionKey; label: string; color: string }[] = [
  { key: 'taskResponse', label: 'Task Response', color: '#2563EB' },
  { key: 'coherenceCohesion', label: 'Coherence & Cohesion', color: '#7C3AED' },
  { key: 'lexicalResource', label: 'Lexical Resource', color: '#D97706' },
  { key: 'grammaticalRange', label: 'Grammar', color: '#059669' },
]

const criterionForAttempt = (
  attempt: TrendAttempt & {
    task1: TaskScores & { criteria: Record<CriterionKey, number> }
    task2: TaskScores & { criteria: Record<CriterionKey, number> }
  },
  key: CriterionKey,
) => {
  return Math.round(
    attempt.task1.criteria[key] * 0.33 +
    attempt.task2.criteria[key] * 0.67,
  )
}

const hasCriteria = (
  attempt: TrendAttempt,
): attempt is TrendAttempt & {
  task1: TaskScores & { criteria: Record<CriterionKey, number> }
  task2: TaskScores & { criteria: Record<CriterionKey, number> }
} => attempt.task1.criteria !== null && attempt.task2.criteria !== null

const formatDate = (date: string, options: Intl.DateTimeFormatOptions) =>
  new Date(`${date}T00:00:00`).toLocaleDateString('en-AU', options)

export default function ScoreTrend({
  points,
  showCriteria = true,
  freeTier = false,
}: ScoreTrendProps) {
  const [examType, setExamType] = useState<'all' | ExamType>('all')
  const [comparison, setComparison] = useState<Comparison>('overall')
  const selectedComparison = !showCriteria && comparison === 'criteria' ? 'overall' : comparison
  const [timeframe, setTimeframe] = useState<Timeframe>('last10')
  const selectedTimeframe = freeTier && timeframe !== 'custom' ? 'all' : timeframe
  const [startDate, setStartDate] = useState('')
  const [endDate, setEndDate] = useState('')

  const series: TrendSeries[] = selectedComparison === 'tasks'
    ? [
        { key: 'task1', label: 'Task 1', color: '#2563EB' },
        { key: 'task2', label: 'Task 2', color: '#059669' },
      ]
    : selectedComparison === 'criteria'
      ? criteria.map(({ key, label, color }) => ({ key, label, color }))
      : [{ key: 'overall', label: 'Overall exam', color: '#2563EB' }]

  const matchingAttempts = points
    .filter(attempt => examType === 'all' || attempt.examType === examType)
    .filter(attempt => {
      if (selectedTimeframe !== 'custom') return true
      return (!startDate || attempt.date >= startDate) &&
        (!endDate || attempt.date <= endDate)
    })
    .sort((a, b) => a.date.localeCompare(b.date))

  const limitedAttempts = selectedTimeframe === 'last10'
    ? matchingAttempts.slice(-10)
    : selectedTimeframe === 'last20'
      ? matchingAttempts.slice(-20)
      : matchingAttempts

  const trendPoints: TrendPoint[] = limitedAttempts.flatMap(attempt => {
    let values: Record<string, number>

    if (selectedComparison === 'criteria') {
      if (!hasCriteria(attempt)) return []
      values = Object.fromEntries(criteria.map(({ key }) => [
        key,
        criterionForAttempt(attempt, key),
      ]))
    } else {
      values = selectedComparison === 'tasks'
        ? {
            task1: attempt.task1.score,
            task2: attempt.task2.score,
          }
        : {
            overall: attempt.overallScore,
          }
    }

    return [{ id: attempt.id, date: attempt.date, values }]
  })

  const primarySeriesKey = series[0].key
  const trendChange = trendPoints.length > 1
    ? trendPoints[trendPoints.length - 1].values[primarySeriesKey] -
      trendPoints[0].values[primarySeriesKey]
    : 0
  const trendDirection = trendChange > 0.05
    ? 'improving ↑'
    : trendChange < -0.05
      ? 'declining ↓'
      : 'stable →'
  const timeframeLabel = selectedTimeframe === 'last10'
    ? 'Last 10 exams'
    : selectedTimeframe === 'last20'
      ? 'Last 20 exams'
      : selectedTimeframe === 'custom'
        ? `${startDate || 'Any date'} to ${endDate || 'Any date'}`
        : 'All exams'
  const comparisonSummary = selectedComparison === 'tasks'
    ? 'Task 1 and Task 2 scores side by side'
    : selectedComparison === 'criteria'
      ? 'Four weighted criteria · Weighted overall exam'
      : `Overall band score · ${trendDirection}`

  return (
    <section className="score-trend" aria-label="Score trend">
      <div className="score-trend-intro">
        <h2 className="score-trend-heading">Score Trend</h2>
        <p>
          {showCriteria
            ? 'Compare overall performance, both tasks, or all four criteria across exam dates.'
            : 'Compare overall performance and task band scores across your available submissions.'}
        </p>
      </div>

      <div className="score-trend-controls">
        <label className="score-trend-control">
          <span>Exam type</span>
          <select
            value={examType}
            onChange={event => setExamType(event.target.value as 'all' | ExamType)}
          >
            <option value="all">All exams</option>
            <option value="General">General</option>
            <option value="Academic">Academic</option>
          </select>
        </label>

        <label className="score-trend-control">
          <span>Compare</span>
          <select
            value={selectedComparison}
            onChange={event => setComparison(event.target.value as Comparison)}
          >
            <option value="overall">Overall exam</option>
            <option value="tasks">Task 1 vs Task 2</option>
            {showCriteria && <option value="criteria">All criteria</option>}
          </select>
        </label>

        <label className="score-trend-control">
          <span>Timeframe</span>
          <select
            value={selectedTimeframe}
            onChange={event => setTimeframe(event.target.value as Timeframe)}
          >
            {!freeTier && <option value="last10">Last 10 exams</option>}
            {!freeTier && <option value="last20">Last 20 exams</option>}
            <option value="all">All exams</option>
            <option value="custom">Custom date range</option>
          </select>
        </label>

        {selectedTimeframe === 'custom' && (
          <>
            <label className="score-trend-control">
              <span>From</span>
              <input
                type="date"
                value={startDate}
                max={endDate || undefined}
                onChange={event => setStartDate(event.target.value)}
              />
            </label>
            <label className="score-trend-control">
              <span>To</span>
              <input
                type="date"
                value={endDate}
                min={startDate || undefined}
                onChange={event => setEndDate(event.target.value)}
              />
            </label>
          </>
        )}
      </div>

      {trendPoints.length === 0 ? (
        <div className="score-trend-empty" role="status">
          <div>
            <strong>
              {points.length === 0
                ? 'No Historic Submissions Available'
                : 'No exam attempts match these filters'}
            </strong>
            <span>
              {points.length === 0
                ? 'Submit an exam to see your score trends here.'
                : 'Try adjusting the exam type or timeframe.'}
            </span>
          </div>
        </div>
      ) : (
        <ScoreTrendChart points={trendPoints} series={series} />
      )}

      <div className="score-trend-summary">
        <span>
          {trendPoints.length} {trendPoints.length === 1 ? 'attempt' : 'attempts'}
          {' · '}
          {examType === 'all' ? 'All exam types' : examType}
          {' · '}
          {timeframeLabel}
        </span>
        <span className="score-trend-summary-detail">{comparisonSummary}</span>
      </div>
    </section>
  )
}

function ScoreTrendChart({
  points,
  series,
}: {
  points: TrendPoint[]
  series: TrendSeries[]
}) {
  const chartContainerRef = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(760)
  const height = 310

  useEffect(() => {
    const container = chartContainerRef.current
    if (!container) return

    const resizeObserver = new ResizeObserver(([entry]) => {
      setWidth(Math.max(320, Math.round(entry.contentRect.width)))
    })
    resizeObserver.observe(container)
    return () => resizeObserver.disconnect()
  }, [])

  const plot = { left: 52, right: 24, top: 42, bottom: 58 }
  const plotWidth = width - plot.left - plot.right
  const plotHeight = height - plot.top - plot.bottom
  const yFor = (value: number) => plot.top + ((9 - value) / 9) * plotHeight
  const groupWidth = plotWidth / points.length
  const availableBarWidth = Math.max(groupWidth - 20, 8)
  const barGap = series.length > 1 ? 3 : 0
  const barWidth = Math.max(
    4,
    Math.min(
      34,
      (availableBarWidth - barGap * (series.length - 1)) / series.length,
    ),
  )
  const seriesWidth = barWidth * series.length + barGap * (series.length - 1)
  const dateLabelInterval = Math.max(1, Math.ceil(60 / groupWidth))

  return (
    <div className="score-trend-chart-area">
      <div className="score-trend-legend" aria-label="Chart series">
        {series.map(item => (
          <span className="score-trend-legend-item" key={item.key}>
            <span className="score-trend-legend-swatch" style={{ background: item.color }} />
            {item.label}
          </span>
        ))}
      </div>
      <div className="score-trend-chart-container" ref={chartContainerRef}>
        <svg
          viewBox={`0 0 ${width} ${height}`}
          width={width}
          height={height}
          className="score-trend-chart"
          role="img"
          aria-label={`IELTS ${series.map(item => item.label).join(', ')} scores grouped by exam date`}
        >
          {[0, 3, 6, 9].map(tick => {
            const y = yFor(tick)
            return (
              <g key={tick}>
                <line
                  x1={plot.left}
                  y1={y}
                  x2={width - plot.right}
                  y2={y}
                  stroke="#E2E8F0"
                  strokeWidth="1"
                />
                <text
                  x={plot.left - 12}
                  y={y + 4}
                  textAnchor="end"
                  className="score-trend-axis-label"
                >
                  {tick}
                </text>
              </g>
            )
          })}

          <line
            x1={plot.left}
            y1={height - plot.bottom}
            x2={width - plot.right}
            y2={height - plot.bottom}
            stroke="#CBD5E1"
            strokeWidth="1"
          />

          {points.map((point, pointIndex) => {
            const groupCenter = plot.left + groupWidth * pointIndex + groupWidth / 2
            const groupStart = groupCenter - seriesWidth / 2

            return (
              <g key={point.id}>
                {series.map((item, seriesIndex) => {
                  const value = point.values[item.key]
                  const x = groupStart + seriesIndex * (barWidth + barGap)
                  const y = yFor(value)
                  const dateLabel = formatDate(point.date, { month: 'short', day: 'numeric' })

                  return (
                    <g key={item.key}>
                      <rect
                        x={x}
                        y={y}
                        width={barWidth}
                        height={height - plot.bottom - y}
                        rx="4"
                        fill={item.color}
                        fillOpacity="0.86"
                      >
                        <title>{`${dateLabel} · ${item.label}: ${value.toFixed(1)}`}</title>
                      </rect>
                      {barWidth >= 20 && (
                        <text
                          x={x + barWidth / 2}
                          y={y - 7}
                          textAnchor="middle"
                          className="score-trend-value-label"
                        >
                          {value.toFixed(1)}
                        </text>
                      )}
                    </g>
                  )
                })}

                {(pointIndex % dateLabelInterval === 0 || pointIndex === points.length - 1) && (
                  <text
                    x={groupCenter}
                    y={height - 32}
                    textAnchor="middle"
                    className="score-trend-axis-label"
                  >
                    {formatDate(point.date, { month: 'short', day: 'numeric' })}
                  </text>
                )}
              </g>
            )
          })}

          <text
            x={(plot.left + width - plot.right) / 2}
            y={height - 7}
            textAnchor="middle"
            className="score-trend-axis-title"
          >
            Exam date
          </text>
        </svg>
      </div>
    </div>
  )
}
