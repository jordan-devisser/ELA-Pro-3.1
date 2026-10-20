import type {
  Reviewer,
  SubmissionDetail,
  SubmissionSummary,
  SubmissionTaskDetail,
} from './useSubmissionHistory'

const criteria = (
  taskResponse: number,
  coherenceCohesion: number,
  lexicalResource: number,
  grammaticalRangeAccuracy: number,
) => ({
  task_response: taskResponse,
  coherence_cohesion: coherenceCohesion,
  lexical_resource: lexicalResource,
  grammatical_range_accuracy: grammaticalRangeAccuracy,
})

const summaries: SubmissionSummary[] = [
  {
    submission_id: 104,
    exam_type: 'academic',
    started_at: '2026-10-12T09:00:00Z',
    submitted_at: '2026-10-12T10:00:00Z',
    grading_state: 'human_reviewed',
    overall_band: 7,
    task_1: {
      response_id: 2041,
      task_id: 31,
      task_type_id: 1,
      task_type_name: 'Academic Task 1',
      task_number: 1,
      word_count: 176,
      grading_state: 'human_reviewed',
      overall_band: 7,
      criteria: criteria(7, 7, 7, 7),
    },
    task_2: {
      response_id: 2042,
      task_id: 32,
      task_type_id: 2,
      task_type_name: 'Academic Task 2',
      task_number: 2,
      word_count: 284,
      grading_state: 'human_reviewed',
      overall_band: 7,
      criteria: criteria(7, 7, 7, 7),
    },
  },
  {
    submission_id: 103,
    exam_type: 'general',
    started_at: '2026-10-05T09:00:00Z',
    submitted_at: '2026-10-05T10:00:00Z',
    grading_state: 'partially_reviewed',
    overall_band: 6.5,
    task_1: {
      response_id: 2031,
      task_id: 29,
      task_type_id: 3,
      task_type_name: 'General Task 1',
      task_number: 1,
      word_count: 164,
      grading_state: 'human_reviewed',
      overall_band: 6.5,
      criteria: criteria(7, 6, 6, 7),
    },
    task_2: {
      response_id: 2032,
      task_id: 30,
      task_type_id: 4,
      task_type_name: 'General Task 2',
      task_number: 2,
      word_count: 271,
      grading_state: 'ai_graded',
      overall_band: 6.5,
      criteria: criteria(6, 7, 6, 7),
    },
  },
  {
    submission_id: 102,
    exam_type: 'academic',
    started_at: '2026-09-28T09:00:00Z',
    submitted_at: '2026-09-28T10:00:00Z',
    grading_state: 'ai_graded',
    overall_band: 6,
    task_1: {
      response_id: 2021,
      task_id: 27,
      task_type_id: 1,
      task_type_name: 'Academic Task 1',
      task_number: 1,
      word_count: 158,
      grading_state: 'ai_graded',
      overall_band: 5.5,
      criteria: criteria(5, 6, 5, 6),
    },
    task_2: {
      response_id: 2022,
      task_id: 28,
      task_type_id: 2,
      task_type_name: 'Academic Task 2',
      task_number: 2,
      word_count: 253,
      grading_state: 'ai_graded',
      overall_band: 6,
      criteria: criteria(6, 6, 6, 6),
    },
  },
]

const taskDetail = (
  summary: SubmissionSummary['task_1'],
  instruction: string,
  responseText: string,
  graderType: 'ai' | 'human',
  reviewer: Reviewer | null,
): SubmissionTaskDetail => {
  const score = summary.overall_band ?? 0
  return {
    ...summary,
    instruction,
    image_url: null,
    min_words: summary.task_number === 1 ? 150 : 250,
    response_text: responseText,
    result: summary.overall_band === null || summary.criteria === null
      ? null
      : {
          revision: graderType === 'human' ? 2 : 1,
          grader_type: graderType,
          reviewed_by: reviewer,
          graded_at: '2026-10-12T11:30:00Z',
          overall_band: score,
          feedback_summary: 'Your response addresses the task. Develop supporting details and proofread carefully.',
          criteria: [
            {
              criterion: 'task_response',
              name: summary.task_number === 1 ? 'Task Achievement' : 'Task Response',
              band: summary.criteria.task_response,
              comment: 'Your main points are relevant; adding specific supporting examples would make them stronger.',
              annotations: [
                {
                  start_offset: 0,
                  end_offset: 42,
                  quoted_text: responseText.slice(0, 42),
                  feedback: 'A clear opening. Consider stating the main point more directly.',
                },
              ],
            },
            {
              criterion: 'coherence_cohesion',
              name: 'Coherence & Cohesion',
              band: summary.criteria.coherence_cohesion,
              comment: 'The response follows a logical order. Use a wider range of linking phrases.',
              annotations: [],
            },
            {
              criterion: 'lexical_resource',
              name: 'Lexical Resource',
              band: summary.criteria.lexical_resource,
              comment: 'Vocabulary is appropriate; look for opportunities to use more precise terms.',
              annotations: [],
            },
            {
              criterion: 'grammatical_range_accuracy',
              name: 'Grammatical Range & Accuracy',
              band: summary.criteria.grammatical_range_accuracy,
              comment: 'Sentence structures are clear. Check punctuation in longer sentences.',
              annotations: [],
            },
          ],
        },
  }
}

const responseTextTask1 =
  'The chart shows how daily public transport use changed over the period. Overall, usage increased, with the largest change among younger adults.'
const responseTextTask2 =
  'Public transport can reduce traffic and make cities easier to navigate. Governments should invest in reliable services while also maintaining essential roads.'

const details: Record<number, SubmissionDetail> = Object.fromEntries(
  summaries.map(summary => {
    const reviewer: Reviewer = { user_id: 7, first_name: 'Jordan', last_name: 'Lee' }
    return [
      summary.submission_id,
      {
        ...summary,
        task_1: taskDetail(
          summary.task_1,
          'The chart shows changes in daily public transport use across several age groups. Summarise the main features and make comparisons.',
          responseTextTask1,
          summary.task_1.grading_state === 'human_reviewed' ? 'human' : 'ai',
          summary.task_1.grading_state === 'human_reviewed' ? reviewer : null,
        ),
        task_2: taskDetail(
          summary.task_2,
          'Some people think governments should invest more in public transport than roads. Discuss both views and give your opinion.',
          responseTextTask2,
          summary.task_2.grading_state === 'human_reviewed' ? 'human' : 'ai',
          summary.task_2.grading_state === 'human_reviewed' ? reviewer : null,
        ),
      },
    ]
  }),
) as Record<number, SubmissionDetail>

export const MOCK_SUBMISSION_SUMMARIES = summaries
export const MOCK_SUBMISSION_DETAILS = details
