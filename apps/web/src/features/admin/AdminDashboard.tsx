import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { InteractionRequiredAuthError } from '@azure/msal-browser'
import { useMsal } from '@azure/msal-react'

import { tokenRequest } from '../../auth/msalConfig'
import toastService from '../../services/toastService'
import './AdminDashboard.css'

interface AdminDashboardProps {
  firstName: string
}

type AdminTab = 'users' | 'subscriptions' | 'metrics' | 'audit'
type UserRole = 'Student' | 'Teacher' | 'Admin'
type PreregisteredRole = 'teacher' | 'admin'
type SubscriptionPlan = string
type SubscriptionStatus = 'Active' | 'Cancelled' | 'Expired'
type SubscriptionPlanFilter = string
type SubscriptionCycleFilter = string
type UserSortKey = 'id' | 'name' | 'role' | 'email' | 'plan' | 'status' | 'joined'
type SubscriptionSortKey =
  | 'id'
  | 'name'
  | 'plan'
  | 'status'
  | 'expiryDate'
  | 'cycle'
  | 'amount'
type SortDirection = 'asc' | 'desc'

interface AdminUser {
  id: string
  userId: number
  name: string
  role: UserRole
  email: string
  plan: string
  status: 'Active' | 'Inactive'
  joined: string
  joinedAt: string
}

interface PreregisteredUserResponse {
  id: number
  email: string
  first_name: string
  last_name: string
  role: PreregisteredRole
  is_active: boolean
  entra_identity_linked: false
}

interface AdminUserResponse {
  id: number
  email: string
  first_name: string
  last_name: string
  role: 'student' | 'teacher' | 'admin'
  is_active: boolean
  created_at: string
  subscription: {
    id: number
    plan_id: number
    plan_name: string
    end_date: string
    status_name: SubscriptionStatus
  } | null
}

function isAdminUserResponse(value: unknown): value is AdminUserResponse {
  if (!value || typeof value !== 'object') return false
  const user = value as Partial<AdminUserResponse>
  const subscription = user.subscription
  return typeof user.id === 'number' &&
    typeof user.email === 'string' &&
    typeof user.first_name === 'string' &&
    typeof user.last_name === 'string' &&
    ['student', 'teacher', 'admin'].includes(user.role ?? '') &&
    typeof user.is_active === 'boolean' &&
    typeof user.created_at === 'string' &&
    (subscription === null || (
      subscription !== undefined &&
      typeof subscription === 'object' &&
      typeof subscription.id === 'number' &&
      typeof subscription.plan_id === 'number' &&
      typeof subscription.plan_name === 'string' &&
      ['Active', 'Cancelled', 'Expired'].includes(subscription.status_name) &&
      typeof subscription.end_date === 'string'
    ))
}

interface AdminUserMutationResponse {
  id: number
  role: 'student' | 'teacher' | 'admin'
  is_active: boolean
}

interface SubscriptionPlanResponse {
  id: number
  name: string
  price: string | number
  billing_interval: 'month' | 'year' | 'once'
  interval_count: number
  is_active: boolean
}

interface ApiErrorBody {
  detail?: string | { message?: string }
}

interface AdminSubscription {
  id: string
  userId: number
  subscriptionId: number
  planId: number
  name: string
  plan: SubscriptionPlan
  status: SubscriptionStatus
  expiryDate: string
  expiryAt: string
  cycle: string
  amount: string
  amountValue: number | null
}

type ActivityTable =
  | 'users'
  | 'subscriptions'
  | 'subscription_plans'
  | 'tasks'
  | 'submissions'
  | 'review_requests'
  | 'results_overall'
  | 'extra_review_purchases'

interface ActivityUser {
  user_id: number
  first_name: string
  last_name: string
}

interface ActivityItem {
  id: number
  logged_at: string
  event: string
  message: string
  actor: ActivityUser | null
  subject: ActivityUser | null
  table: ActivityTable
  action: 'insert' | 'update' | 'delete'
  record_id: number
  changed_fields: string[]
}

interface AdminDashboardMetrics {
  generated_at: string
  currency: 'AUD'
  period: {
    months: number
    window_days: number
    window_start: string
    window_end: string
  }
  overview: {
    total_students: number
    total_teachers: number
    active_subscriptions: number
    mrr_aud: number | string
    new_signups: number
    churn_rate_percent: number | null
    churn_change_percentage_points: number | null
  }
  series: {
    month: string
    exam_active_students: number
    mrr_aud: number | string
    disputed_responses: number
  }[]
  key_metrics: {
    average_exam_completion_seconds: number | null
    submissions_per_active_student_per_week: number | null
    average_band_score: number | null
    dispute_rate_percent: number | null
    resolution_rate_percent: number | null
    nps_score: number | null
  }
  unavailable_metrics: string[]
}

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000'
const ADMIN_USERS_PATH = '/api/v1/admin/users'
const SUBSCRIPTION_PLANS_PATH = '/api/v1/admin/subscription-plans'
const ADMIN_ACTIVITY_PATH = '/api/v1/admin/activity'
const ADMIN_METRICS_PATH = '/api/v1/admin/metrics'
const HEALTH_READY_PATH = '/api/v1/health/ready'
const ACTIVITY_PAGE_SIZES = [10, 25, 50, 100, 200] as const
const USER_PAGE_SIZES = [10, 25, 50, 100] as const
const ACTIVITY_TABLES: { value: ActivityTable; label: string }[] = [
  { value: 'users', label: 'Users' },
  { value: 'subscriptions', label: 'Subscriptions' },
  { value: 'subscription_plans', label: 'Subscription plans' },
  { value: 'tasks', label: 'Tasks' },
  { value: 'submissions', label: 'Submissions' },
  { value: 'review_requests', label: 'Review requests' },
  { value: 'results_overall', label: 'Results' },
  { value: 'extra_review_purchases', label: 'Extra review purchases' },
]

async function getApiError(response: Response): Promise<string> {
  const body = (await response.json().catch(() => null)) as ApiErrorBody | null
  if (typeof body?.detail === 'string') return body.detail
  if (typeof body?.detail?.message === 'string') return body.detail.message
  return `The request failed (${response.status}). Please try again.`
}

function formatPlanCycle(interval: SubscriptionPlanResponse['billing_interval'], count: number): string {
  if (interval === 'once') return 'One-time'
  const unit = interval === 'month' ? 'month' : 'year'
  if (count === 1) return interval === 'month' ? 'Monthly' : 'Yearly'
  return `Every ${count} ${unit}s`
}

function formatPlanPrice(plan: SubscriptionPlanResponse): string {
  const price = typeof plan.price === 'number' ? plan.price : Number(plan.price)
  if (!Number.isFinite(price)) throw new Error(`The API returned an invalid price for ${plan.name}.`)
  return new Intl.NumberFormat(undefined, {
    style: 'currency',
    currency: 'AUD',
  }).format(price)
}

function formatApiDate(date: string | null): string {
  if (!date) return '—'
  const parsed = new Date(date)
  if (Number.isNaN(parsed.getTime())) throw new Error('The API returned an invalid subscription date.')
  return new Intl.DateTimeFormat(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    timeZone: 'UTC',
  }).format(parsed)
}

function mapAdminUser(user: AdminUserResponse): AdminUser {
  return {
    id: `USR-${String(user.id).padStart(3, '0')}`,
    userId: user.id,
    name: `${user.first_name} ${user.last_name}`,
    role: user.role === 'student' ? 'Student' : user.role === 'teacher' ? 'Teacher' : 'Admin',
    email: user.email,
    plan: user.subscription?.plan_name ?? '—',
    status: user.is_active ? 'Active' : 'Inactive',
    joined: new Intl.DateTimeFormat(undefined, {
      month: 'short',
      day: 'numeric',
      year: 'numeric',
    }).format(new Date(user.created_at)),
    joinedAt: user.created_at,
  }
}

const tabs: { id: AdminTab; label: string }[] = [
  { id: 'users', label: 'User Management' },
  { id: 'subscriptions', label: 'Subscriptions' },
  { id: 'metrics', label: 'Site Metrics' },
  { id: 'audit', label: 'Audit Log' },
]

interface ActivityFilters {
  table: string
  actorId: string
  period: ActivityPeriod
  sinceDate: string
  sinceTime: string
  untilDate: string
  untilTime: string
  includeSystem: boolean
}

type ActivityPeriod = '7' | '30' | '90' | 'all' | 'manual'

function readActivityFilters(form: HTMLFormElement): ActivityFilters {
  const formData = new FormData(form)
  const value = (name: string) => String(formData.get(name) ?? '')
  const period = value('period')
  if (period !== '7' && period !== '30' && period !== '90' && period !== 'all' && period !== 'manual') {
    throw new Error('Choose a valid activity period.')
  }
  return {
    table: value('table'),
    actorId: value('actorId'),
    period,
    sinceDate: value('sinceDate'),
    sinceTime: value('sinceTime'),
    untilDate: value('untilDate'),
    untilTime: value('untilTime'),
    includeSystem: formData.has('includeSystem'),
  }
}

function buildActivityQuery(filters: ActivityFilters): URLSearchParams {
  const params = new URLSearchParams()
  if (filters.table) params.set('table', filters.table)

  const actorId = filters.actorId.trim()
  if (actorId) {
    if (!/^[1-9]\d*$/.test(actorId)) {
      throw new Error('Actor ID must be a whole number greater than or equal to 1.')
    }
    params.set('actor_id', actorId)
  }

  if (filters.period !== 'manual') {
    const until = new Date()
    if (filters.period !== 'all') {
      const since = new Date(until.getTime() - Number(filters.period) * 24 * 60 * 60 * 1000)
      params.set('since', since.toISOString())
    }
    params.set('until', until.toISOString())
    if (filters.includeSystem) params.set('include_system', 'true')
    return params
  }

  if (Boolean(filters.sinceDate) !== Boolean(filters.sinceTime)) {
    throw new Error('Enter both a start date and a start time.')
  }
  if (Boolean(filters.untilDate) !== Boolean(filters.untilTime)) {
    throw new Error('Enter both an end date and an end time.')
  }
  const since = filters.sinceDate ? new Date(`${filters.sinceDate}T${filters.sinceTime}`) : null
  const until = filters.untilDate ? new Date(`${filters.untilDate}T${filters.untilTime}`) : null
  if (since && Number.isNaN(since.getTime())) throw new Error('Enter a valid start date and time.')
  if (until && Number.isNaN(until.getTime())) throw new Error('Enter a valid end date and time.')
  if (since && until && since >= until) {
    throw new Error('The start date and time must be earlier than the end date and time.')
  }
  if (since) params.set('since', since.toISOString())
  if (until) params.set('until', until.toISOString())
  if (filters.includeSystem) params.set('include_system', 'true')

  return params
}

function isActivityItem(value: unknown): value is ActivityItem {
  if (!value || typeof value !== 'object') return false
  const item = value as Partial<ActivityItem>
  const validUser = (user: unknown): user is ActivityUser | null =>
    user === null || (
      typeof user === 'object' &&
      user !== null &&
      typeof (user as ActivityUser).user_id === 'number' &&
      typeof (user as ActivityUser).first_name === 'string' &&
      typeof (user as ActivityUser).last_name === 'string'
    )

  return typeof item.id === 'number' &&
    typeof item.logged_at === 'string' &&
    typeof item.event === 'string' &&
    typeof item.message === 'string' &&
    validUser(item.actor) &&
    validUser(item.subject) &&
    typeof item.table === 'string' &&
    ['insert', 'update', 'delete'].includes(item.action ?? '') &&
    typeof item.record_id === 'number' &&
    Array.isArray(item.changed_fields) &&
    item.changed_fields.every(field => typeof field === 'string')
}

function isAdminUserMutationResponse(value: unknown): value is AdminUserMutationResponse {
  if (!value || typeof value !== 'object') return false
  const user = value as Partial<AdminUserMutationResponse>
  return typeof user.id === 'number' &&
    ['student', 'teacher', 'admin'].includes(user.role ?? '') &&
    typeof user.is_active === 'boolean'
}

function formatActivityDate(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return 'Unknown date'
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(date)
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}

function isNullableFiniteNumber(value: unknown): value is number | null {
  return value === null || (typeof value === 'number' && Number.isFinite(value))
}

function isNonNegativeInteger(value: unknown): value is number {
  return typeof value === 'number' && Number.isInteger(value) && value >= 0
}

function isMetricsResponse(value: unknown): value is AdminDashboardMetrics {
  if (!isRecord(value) || !isRecord(value.period) ||
      !isRecord(value.overview) || !isRecord(value.key_metrics) ||
      !Array.isArray(value.series) || !Array.isArray(value.unavailable_metrics)) {
    return false
  }

  const { period, overview, key_metrics: keyMetrics } = value
  const validMoney = (amount: unknown) =>
    (typeof amount === 'number' || typeof amount === 'string') &&
    Number.isFinite(Number(amount)) &&
    Number(amount) >= 0

  return value.currency === 'AUD' &&
    typeof value.generated_at === 'string' &&
    Number.isInteger(period.months) &&
    Number.isInteger(period.window_days) &&
    typeof period.window_start === 'string' &&
    typeof period.window_end === 'string' &&
    isNonNegativeInteger(overview.total_students) &&
    isNonNegativeInteger(overview.total_teachers) &&
    isNonNegativeInteger(overview.active_subscriptions) &&
    validMoney(overview.mrr_aud) &&
    isNonNegativeInteger(overview.new_signups) &&
    isNullableFiniteNumber(overview.churn_rate_percent) &&
    isNullableFiniteNumber(overview.churn_change_percentage_points) &&
    isNullableFiniteNumber(keyMetrics.average_exam_completion_seconds) &&
    isNullableFiniteNumber(keyMetrics.submissions_per_active_student_per_week) &&
    isNullableFiniteNumber(keyMetrics.average_band_score) &&
    isNullableFiniteNumber(keyMetrics.dispute_rate_percent) &&
    isNullableFiniteNumber(keyMetrics.resolution_rate_percent) &&
    isNullableFiniteNumber(keyMetrics.nps_score) &&
    value.series.every(point =>
      isRecord(point) &&
      typeof point.month === 'string' &&
      isNonNegativeInteger(point.exam_active_students) &&
      validMoney(point.mrr_aud) &&
      isNonNegativeInteger(point.disputed_responses),
    ) &&
    value.unavailable_metrics.every(metric => typeof metric === 'string')
}

function formatAud(value: number | string | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return 'N/A'
  return new Intl.NumberFormat(undefined, {
    style: 'currency',
    currency: 'AUD',
    maximumFractionDigits: 2,
  }).format(Number(value))
}

function formatMetric(value: number | null | undefined, options?: Intl.NumberFormatOptions): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return 'N/A'
  return new Intl.NumberFormat(undefined, options).format(value)
}

function formatPercent(value: number | null | undefined): string {
  return value === null || value === undefined
    ? 'N/A'
    : `${formatMetric(value, { maximumFractionDigits: 1 })}%`
}

function formatDuration(seconds: number | null): string {
  if (seconds === null || !Number.isFinite(seconds)) return 'N/A'
  const hours = Math.floor(seconds / 3600)
  const minutes = Math.floor((seconds % 3600) / 60)
  const remainderSeconds = Math.floor(seconds % 60)
  if (hours > 0) return `${hours}h ${minutes}m`
  if (minutes > 0) return `${minutes}m ${remainderSeconds}s`
  return `${remainderSeconds}s`
}

function formatMetricMonth(month: string): string {
  const match = /^(\d{4})-(\d{2})/.exec(month)
  if (!match) return month
  const date = new Date(Number(match[1]), Number(match[2]) - 1, 1)
  return new Intl.DateTimeFormat(undefined, { month: 'short' }).format(date)
}

function SectionTitle({ children }: { children: string }) {
  return <h2 className="admin-section-title">{children}</h2>
}

function Badge({ label, tone }: { label: string; tone: string }) {
  return <span className={`admin-badge admin-badge--${tone}`}>{label}</span>
}

function Chart({ data, color, formatValue }: {
  data: { value: number; label: string }[]
  color: string
  formatValue: (value: number) => string
}) {
  const maximum = Math.max(1, ...data.map(item => item.value))

  if (data.length === 0) {
    return <p className="admin-chart-footnote">No monthly data available.</p>
  }

  return (
    <div className="admin-chart" role="img" aria-label="Monthly values shown as a bar chart">
      {data.map(({ value, label }) => (
        <div className="admin-chart-column" key={label}>
          <span className="admin-chart-value">{formatValue(value)}</span>
          <div
            className="admin-chart-bar"
            style={{ height: `${(value / maximum) * 80}px`, backgroundColor: color }}
          />
          <span className="admin-chart-label">{label}</span>
        </div>
      ))}
    </div>
  )
}

function AdminDashboard({ firstName }: AdminDashboardProps) {
  const { instance, accounts } = useMsal()
  const [activeTab, setActiveTab] = useState<AdminTab>('users')
  const [userSort, setUserSort] = useState<{ key: UserSortKey; direction: SortDirection }>({
    key: 'id',
    direction: 'asc',
  })
  const [subscriptionSort, setSubscriptionSort] = useState<{
    key: SubscriptionSortKey
    direction: SortDirection
  }>({ key: 'id', direction: 'asc' })
  const [activityPeriod, setActivityPeriod] = useState<ActivityPeriod>('7')
  const [activityTable, setActivityTable] = useState('')
  const [activityActorId, setActivityActorId] = useState('')
  const [activitySinceDate, setActivitySinceDate] = useState('')
  const [activitySinceTime, setActivitySinceTime] = useState('')
  const [activityUntilDate, setActivityUntilDate] = useState('')
  const [activityUntilTime, setActivityUntilTime] = useState('')
  const [activityPageSize, setActivityPageSize] = useState<(typeof ACTIVITY_PAGE_SIZES)[number]>(50)
  const [includeSystemActivity, setIncludeSystemActivity] = useState(false)
  const [activityItems, setActivityItems] = useState<ActivityItem[] | null>(null)
  const [activityQuery, setActivityQuery] = useState<string | null>(null)
  const [activityLoadError, setActivityLoadError] = useState<string | null>(null)
  const [activityReportError, setActivityReportError] = useState<string | null>(null)
  const [isLoadingActivity, setIsLoadingActivity] = useState(false)
  const [isDownloadingActivityReport, setIsDownloadingActivityReport] = useState(false)
  const [hasMoreActivity, setHasMoreActivity] = useState(false)
  const [dashboardMetrics, setDashboardMetrics] = useState<AdminDashboardMetrics | null>(null)
  const [isLoadingMetrics, setIsLoadingMetrics] = useState(true)
  const [metricsLoadError, setMetricsLoadError] = useState<string | null>(null)
  const [platformHealth, setPlatformHealth] = useState<'checking' | 'healthy' | 'unavailable'>('checking')
  const [isNewSignupsOpen, setIsNewSignupsOpen] = useState(false)
  const [filterRole, setFilterRole] = useState<'All' | UserRole>('All')
  const [users, setUsers] = useState<AdminUser[] | null>(null)
  const [userPageSize, setUserPageSize] = useState<(typeof USER_PAGE_SIZES)[number]>(10)
  const [userPage, setUserPage] = useState(0)
  const [subscriptionPageSize, setSubscriptionPageSize] = useState<(typeof USER_PAGE_SIZES)[number]>(10)
  const [subscriptionPage, setSubscriptionPage] = useState(0)
  const [userLoadError, setUserLoadError] = useState<string | null>(null)
  const [subscriptionLoadError, setSubscriptionLoadError] = useState<string | null>(null)
  const [editingUserId, setEditingUserId] = useState<string | null>(null)
  const [draftUserRole, setDraftUserRole] = useState<UserRole>('Student')
  const [draftUserStatus, setDraftUserStatus] = useState<AdminUser['status']>('Active')
  const [userMutationError, setUserMutationError] = useState<string | null>(null)
  const [isSavingUser, setIsSavingUser] = useState(false)
  const [isAddUserOpen, setIsAddUserOpen] = useState(false)
  const [newUserFirstName, setNewUserFirstName] = useState('')
  const [newUserLastName, setNewUserLastName] = useState('')
  const [newUserEmail, setNewUserEmail] = useState('')
  const [newUserRole, setNewUserRole] = useState<PreregisteredRole>('teacher')
  const [isCreatingUser, setIsCreatingUser] = useState(false)
  const [createUserError, setCreateUserError] = useState<string | null>(null)
  const [subscriptionPlans, setSubscriptionPlans] = useState<SubscriptionPlanResponse[]>([])
  const [subscriptions, setSubscriptions] = useState<AdminSubscription[] | null>(null)
  const [editingSubscriptionId, setEditingSubscriptionId] = useState<string | null>(null)
  const [subscriptionMutationError, setSubscriptionMutationError] = useState<string | null>(null)
  const [isSavingSubscription, setIsSavingSubscription] = useState(false)
  const [draftPlanId, setDraftPlanId] = useState<string>('')
  const [filterSubscriptionPlan, setFilterSubscriptionPlan] = useState<SubscriptionPlanFilter>('All')
  const [filterSubscriptionCycle, setFilterSubscriptionCycle] = useState<SubscriptionCycleFilter>('All')
  const [userSearch, setUserSearch] = useState('')
  const [studentSearch, setStudentSearch] = useState('')
  const normalizedSearch = userSearch.trim().toLocaleLowerCase()
  const normalizedStudentSearch = studentSearch.trim().toLocaleLowerCase()
  const filteredUsers = (users ?? []).filter(user =>
    (filterRole === 'All' || user.role === filterRole) &&
    (!normalizedSearch ||
      user.id.toLocaleLowerCase().includes(normalizedSearch) ||
      user.name.toLocaleLowerCase().includes(normalizedSearch)),
  )
  const sortedUsers = [...filteredUsers].sort((left, right) => {
    const comparison = userSort.key === 'id'
      ? left.userId - right.userId
      : userSort.key === 'joined'
        ? new Date(left.joinedAt).getTime() - new Date(right.joinedAt).getTime()
        : left[userSort.key].localeCompare(right[userSort.key], undefined, { sensitivity: 'base' })
    const directedComparison = userSort.direction === 'asc' ? comparison : -comparison
    if (directedComparison !== 0) return directedComparison
    if (['role', 'plan', 'status'].includes(userSort.key)) return left.userId - right.userId
    return 0
  })
  const userPageCount = Math.max(1, Math.ceil(sortedUsers.length / userPageSize))
  const displayedUserPage = Math.min(userPage, userPageCount - 1)
  const paginatedUsers = sortedUsers.slice(
    displayedUserPage * userPageSize,
    (displayedUserPage + 1) * userPageSize,
  )
  const firstUserRow = sortedUsers.length === 0 ? 0 : displayedUserPage * userPageSize + 1
  const lastUserRow = Math.min((displayedUserPage + 1) * userPageSize, sortedUsers.length)
  useEffect(() => {
    if (userPage !== displayedUserPage) setUserPage(displayedUserPage)
  }, [displayedUserPage, userPage])

  const toggleUserSort = (key: UserSortKey) => {
    setUserPage(0)
    setUserSort(current => ({
      key,
      direction: current.key === key && current.direction === 'asc' ? 'desc' : 'asc',
    }))
  }
  const currentDate = new Intl.DateTimeFormat(undefined, {
    weekday: 'long',
    month: 'long',
    day: 'numeric',
    year: 'numeric',
  }).format(new Date())
  const metricSeries = dashboardMetrics?.series.map(point => ({
    month: formatMetricMonth(point.month),
    students: point.exam_active_students,
    mrr: Number(point.mrr_aud),
    disputes: point.disputed_responses,
  })) ?? []
  const newSignupUsers = users?.filter(user => {
    if (user.role !== 'Student' || !dashboardMetrics) return false
    const createdAt = new Date(user.joinedAt).getTime()
    return createdAt >= Date.parse(dashboardMetrics.period.window_start) &&
      createdAt < Date.parse(dashboardMetrics.period.window_end)
  }).sort((left, right) => Date.parse(right.joinedAt) - Date.parse(left.joinedAt)) ?? []
  const churnChange = dashboardMetrics?.overview.churn_change_percentage_points
  const editingSubscription = subscriptions?.find(
    subscription => subscription.id === editingSubscriptionId,
  )
  const editingUser = users?.find(user => user.id === editingUserId)
  const filteredSubscriptions = (subscriptions ?? []).filter(subscription =>
    (filterSubscriptionPlan === 'All' || subscription.plan === filterSubscriptionPlan) &&
    (filterSubscriptionCycle === 'All' || subscription.cycle === filterSubscriptionCycle) &&
    (!normalizedStudentSearch ||
      subscription.id.toLocaleLowerCase().includes(normalizedStudentSearch) ||
      subscription.name.toLocaleLowerCase().includes(normalizedStudentSearch)),
  )
  const sortedSubscriptions = [...filteredSubscriptions].sort((left, right) => {
    let comparison: number
    switch (subscriptionSort.key) {
      case 'id':
        comparison = left.userId - right.userId
        break
      case 'expiryDate':
        comparison = new Date(left.expiryAt).getTime() - new Date(right.expiryAt).getTime()
        break
      case 'amount':
        comparison = left.amountValue === null
          ? right.amountValue === null ? 0 : -1
          : right.amountValue === null ? 1 : left.amountValue - right.amountValue
        break
      default:
        comparison = left[subscriptionSort.key].localeCompare(
          right[subscriptionSort.key],
          undefined,
          { sensitivity: 'base' },
        )
    }

    const directedComparison = subscriptionSort.direction === 'asc' ? comparison : -comparison
    if (directedComparison !== 0) return directedComparison
    if (['plan', 'status', 'cycle', 'amount'].includes(subscriptionSort.key)) {
      return left.userId - right.userId
    }
    return 0
  })
  const subscriptionPageCount = Math.max(1, Math.ceil(sortedSubscriptions.length / subscriptionPageSize))
  const displayedSubscriptionPage = Math.min(subscriptionPage, subscriptionPageCount - 1)
  const paginatedSubscriptions = sortedSubscriptions.slice(
    displayedSubscriptionPage * subscriptionPageSize,
    (displayedSubscriptionPage + 1) * subscriptionPageSize,
  )
  const firstSubscriptionRow = sortedSubscriptions.length === 0
    ? 0
    : displayedSubscriptionPage * subscriptionPageSize + 1
  const lastSubscriptionRow = Math.min(
    (displayedSubscriptionPage + 1) * subscriptionPageSize,
    sortedSubscriptions.length,
  )
  useEffect(() => {
    if (subscriptionPage !== displayedSubscriptionPage) setSubscriptionPage(displayedSubscriptionPage)
  }, [displayedSubscriptionPage, subscriptionPage])

  const toggleSubscriptionSort = (key: SubscriptionSortKey) => {
    setSubscriptionPage(0)
    setSubscriptionSort(current => ({
      key,
      direction: current.key === key && current.direction === 'asc' ? 'desc' : 'asc',
    }))
  }
  const subscriptionPlanNames = Array.from(new Set([
    ...subscriptionPlans.map(plan => plan.name),
    ...(subscriptions ?? []).map(subscription => subscription.plan),
  ]))
  const subscriptionCycles = Array.from(new Set((subscriptions ?? []).map(subscription => subscription.cycle)))
  const planDistribution = subscriptionPlanNames.map((name, index) => ({
    label: name,
    count: (subscriptions ?? []).filter(subscription => subscription.plan === name).length,
    color: ({
      premium: '#5b21b6',
      standard: '#8b5cf6',
      free: '#c4b5fd',
    } as Record<string, string>)[name.toLocaleLowerCase()] ??
      ['#059669', '#2563eb'][index % 2],
  }))
  const selectedDraftPlan = subscriptionPlans.find(plan => String(plan.id) === draftPlanId)

  const acquireAdminAccessToken = useCallback(async () => {
    const account = instance.getActiveAccount() ?? accounts[0]
    if (!account) throw new Error('Your signed-in account could not be found. Please sign in again.')

    try {
      const token = await instance.acquireTokenSilent({ ...tokenRequest, account })
      return token.accessToken
    } catch (tokenError) {
      if (tokenError instanceof InteractionRequiredAuthError) {
        void instance.acquireTokenRedirect({ ...tokenRequest, account })
      }
      throw new Error('Unable to get an access token for the admin API. Please sign in again.', {
        cause: tokenError,
      })
    }
  }, [accounts, instance])

  const resetDisplayedActivity = () => {
    setActivityItems(null)
    setActivityQuery(null)
    setHasMoreActivity(false)
    setActivityLoadError(null)
    setActivityReportError(null)
  }

  const syncActivityFilters = (filters: ActivityFilters) => {
    setActivityTable(filters.table)
    setActivityActorId(filters.actorId)
    setActivityPeriod(filters.period)
    setActivitySinceDate(filters.sinceDate)
    setActivitySinceTime(filters.sinceTime)
    setActivityUntilDate(filters.untilDate)
    setActivityUntilTime(filters.untilTime)
    setIncludeSystemActivity(filters.includeSystem)
  }

  const displayActivity = async (form: HTMLFormElement | null, offset = 0, append = false) => {
    setActivityLoadError(null)
    setActivityReportError(null)
    setIsLoadingActivity(true)
    try {
      let filters: URLSearchParams
      if (append && activityQuery !== null) {
        filters = new URLSearchParams(activityQuery)
      } else {
        if (!form) throw new Error('The activity filters form could not be found.')
        const activityFilters = readActivityFilters(form)
        syncActivityFilters(activityFilters)
        filters = buildActivityQuery(activityFilters)
      }
      if (!append) setActivityQuery(filters.toString())
      const params = new URLSearchParams(filters)
      params.set('limit', String(activityPageSize))
      params.set('offset', String(offset))

      const accessToken = await acquireAdminAccessToken()
      const response = await fetch(`${API_BASE_URL}${ADMIN_ACTIVITY_PATH}?${params}`, {
        headers: {
          Accept: 'application/json',
          Authorization: `Bearer ${accessToken}`,
        },
      })
      if (!response.ok) throw new Error(await getApiError(response))

      const items: unknown = await response.json()
      if (!Array.isArray(items) || !items.every(isActivityItem)) {
        throw new Error('The activity API returned an unexpected response.')
      }
      setActivityItems(current => append ? [...(current ?? []), ...items] : items)
      setHasMoreActivity(items.length === activityPageSize)
    } catch (error) {
      setActivityLoadError(error instanceof Error ? error.message : 'Unable to load activity.')
      if (!append) setActivityItems(null)
    } finally {
      setIsLoadingActivity(false)
    }
  }

  const downloadActivityReport = async (form: HTMLFormElement | null) => {
    setActivityReportError(null)
    setActivityLoadError(null)
    setIsDownloadingActivityReport(true)
    try {
      if (!form) throw new Error('The activity filters form could not be found.')
      const activityFilters = readActivityFilters(form)
      syncActivityFilters(activityFilters)
      const params = buildActivityQuery(activityFilters)
      const accessToken = await acquireAdminAccessToken()
      const response = await fetch(`${API_BASE_URL}${ADMIN_ACTIVITY_PATH}/report.pdf?${params}`, {
        headers: {
          Accept: 'application/pdf',
          Authorization: `Bearer ${accessToken}`,
        },
      })
      if (!response.ok) throw new Error(await getApiError(response))
      if (!response.headers.get('Content-Type')?.includes('application/pdf')) {
        throw new Error('The activity report API did not return a PDF.')
      }

      const contentDisposition = response.headers.get('Content-Disposition') ?? ''
      const filename = contentDisposition.match(/filename="?([^";]+)"?/)?.[1] ??
        `admin-activity-${new Date().toISOString().replace(/[:.]/g, '-')}.pdf`
      const objectUrl = URL.createObjectURL(await response.blob())
      const link = document.createElement('a')
      link.href = objectUrl
      link.download = filename
      document.body.append(link)
      link.click()
      link.remove()
      window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000)
    } catch (error) {
      setActivityReportError(error instanceof Error ? error.message : 'Unable to download the activity report.')
    } finally {
      setIsDownloadingActivityReport(false)
    }
  }

  useEffect(() => {
    let isCurrent = true
    let nextCheck: ReturnType<typeof setTimeout> | undefined

    async function checkPlatformHealth() {
      try {
        const response = await fetch(`${API_BASE_URL}${HEALTH_READY_PATH}`, {
          headers: { Accept: 'application/json' },
        })
        if (!response.ok) throw new Error(`Health check failed (${response.status}).`)

        const payload: unknown = await response.json()
        if (
          !isRecord(payload) ||
          payload.status !== 'ready' ||
          payload.database !== 'ok'
        ) {
          throw new Error('The health API returned an unexpected response.')
        }
        if (isCurrent) setPlatformHealth('healthy')
      } catch {
        if (isCurrent) setPlatformHealth('unavailable')
      } finally {
        if (isCurrent) nextCheck = setTimeout(() => void checkPlatformHealth(), 30_000)
      }
    }

    void checkPlatformHealth()
    return () => {
      isCurrent = false
      if (nextCheck !== undefined) clearTimeout(nextCheck)
    }
  }, [])

  useEffect(() => {
    let isCurrent = true

    async function loadDashboardMetrics() {
      setIsLoadingMetrics(true)
      setMetricsLoadError(null)
      try {
        const accessToken = await acquireAdminAccessToken()
        const response = await fetch(`${API_BASE_URL}${ADMIN_METRICS_PATH}?months=6&window_days=30`, {
          headers: {
            Accept: 'application/json',
            Authorization: `Bearer ${accessToken}`,
          },
        })
        if (!response.ok) throw new Error(await getApiError(response))

        const payload: unknown = await response.json()
        if (!isMetricsResponse(payload)) {
          throw new Error('The metrics API returned an unexpected response.')
        }
        if (isCurrent) setDashboardMetrics(payload)
      } catch (error) {
        if (isCurrent) {
          setMetricsLoadError(error instanceof Error ? error.message : 'Unable to load dashboard metrics.')
        }
      } finally {
        if (isCurrent) setIsLoadingMetrics(false)
      }
    }

    void loadDashboardMetrics()
    return () => {
      isCurrent = false
    }
  }, [acquireAdminAccessToken])

  useEffect(() => {
    let isCurrent = true

    async function loadStudentCount() {
      const account = instance.getActiveAccount() ?? accounts[0]
      if (!account) {
        setUserLoadError('Unable to load users: signed-in account not found.')
        setSubscriptionLoadError('Unable to load subscriptions: signed-in account not found.')
        return
      }

      try {
        let accessToken: string
        try {
          const token = await instance.acquireTokenSilent({ ...tokenRequest, account })
          accessToken = token.accessToken
        } catch (tokenError) {
          if (tokenError instanceof InteractionRequiredAuthError) {
            void instance.acquireTokenRedirect({ ...tokenRequest, account })
          }
          throw new Error('Unable to get an access token for the admin API. Please sign in again.', {
            cause: tokenError,
          })
        }

        const response = await fetch(`${API_BASE_URL}${ADMIN_USERS_PATH}`, {
          headers: {
            Accept: 'application/json',
            Authorization: `Bearer ${accessToken}`,
          },
        })
        if (!response.ok) throw new Error(await getApiError(response))

        const plansResponse = await fetch(`${API_BASE_URL}${SUBSCRIPTION_PLANS_PATH}`, {
          headers: {
            Accept: 'application/json',
            Authorization: `Bearer ${accessToken}`,
          },
        })
        if (!plansResponse.ok) throw new Error(await getApiError(plansResponse))

        const adminUsers = (await response.json()) as AdminUserResponse[]
        const plans = (await plansResponse.json()) as SubscriptionPlanResponse[]
        if (
          !Array.isArray(adminUsers) ||
          adminUsers.some(user =>
            typeof user?.id !== 'number' ||
            typeof user.email !== 'string' ||
            typeof user.first_name !== 'string' ||
            typeof user.last_name !== 'string' ||
            !['student', 'teacher', 'admin'].includes(user.role) ||
            typeof user.is_active !== 'boolean' ||
            typeof user.created_at !== 'string' ||
            (user.subscription !== null && (
              typeof user.subscription?.id !== 'number' ||
              typeof user.subscription.plan_id !== 'number' ||
              typeof user.subscription.plan_name !== 'string' ||
              !['Active', 'Cancelled', 'Expired'].includes(user.subscription.status_name) ||
              typeof user.subscription.end_date !== 'string'
            )),
          )
        ) {
          throw new Error('The admin API returned an unexpected users response.')
        }
        if (
          !Array.isArray(plans) ||
          plans.some(plan =>
            typeof plan?.id !== 'number' ||
            typeof plan.name !== 'string' ||
            !['string', 'number'].includes(typeof plan.price) ||
            !['month', 'year', 'once'].includes(plan.billing_interval) ||
            typeof plan.interval_count !== 'number' ||
            typeof plan.is_active !== 'boolean',
          )
        ) {
          throw new Error('The subscription plans API returned an unexpected response.')
        }

        const plansById = new Map(plans.map(plan => [plan.id, plan]))
        const studentSubscriptions = adminUsers.flatMap(user => {
          if (user.role !== 'student' || !user.subscription) return []
          const plan = plansById.get(user.subscription.plan_id)
          return [{
            id: `USR-${String(user.id).padStart(3, '0')}`,
            userId: user.id,
            subscriptionId: user.subscription.id,
            planId: user.subscription.plan_id,
            name: `${user.first_name} ${user.last_name}`,
            plan: user.subscription.plan_name,
            status: user.subscription.status_name,
            expiryDate: formatApiDate(user.subscription.end_date),
            expiryAt: user.subscription.end_date,
            cycle: plan ? formatPlanCycle(plan.billing_interval, plan.interval_count) : '—',
            amount: plan ? formatPlanPrice(plan) : '—',
            amountValue: plan ? Number(plan.price) : null,
          }]
        })

        if (isCurrent) {
          setUsers(adminUsers.map(mapAdminUser))
          setSubscriptionPlans(plans)
          setSubscriptions(studentSubscriptions)
          setUserLoadError(null)
          setSubscriptionLoadError(null)
        }
      } catch (error) {
        if (isCurrent) {
          const message = error instanceof Error ? error.message : 'Unable to load admin data.'
          setUserLoadError(message)
          setSubscriptionLoadError(message)
        }
      }
    }

    void loadStudentCount()
    return () => {
      isCurrent = false
    }
  }, [accounts, instance])

  const openSubscriptionEditor = (subscription: AdminSubscription) => {
    setEditingSubscriptionId(subscription.id)
    setDraftPlanId(String(subscription.planId))
    setSubscriptionMutationError(null)
  }

  const saveSubscriptionChanges = async () => {
    if (!editingSubscription) return
    const plan = selectedDraftPlan
    if (!plan) {
      setSubscriptionMutationError('Select an active subscription plan.')
      return
    }

    const account = instance.getActiveAccount() ?? accounts[0]
    if (!account) {
      setSubscriptionMutationError('Your signed-in account could not be found. Please sign in again.')
      return
    }

    setIsSavingSubscription(true)
    setSubscriptionMutationError(null)
    try {
      let accessToken: string
      try {
        const token = await instance.acquireTokenSilent({ ...tokenRequest, account })
        accessToken = token.accessToken
      } catch (tokenError) {
        if (tokenError instanceof InteractionRequiredAuthError) {
          void instance.acquireTokenRedirect({ ...tokenRequest, account })
        }
        throw new Error('Unable to get an access token for the admin API. Please sign in again.', {
          cause: tokenError,
        })
      }

      const response = await fetch(
        `${API_BASE_URL}${ADMIN_USERS_PATH}/${editingSubscription.userId}/subscriptions/change-plan`,
        {
          method: 'POST',
          headers: {
            Accept: 'application/json',
            'Content-Type': 'application/json',
            Authorization: `Bearer ${accessToken}`,
          },
          body: JSON.stringify({ plan_id: plan.id }),
        },
      )
      if (!response.ok) throw new Error(await getApiError(response))

      const updated = (await response.json()) as {
        id: number
        plan_id: number
        plan_name: string
        end_date: string
        status_name: SubscriptionStatus
        cancels_at_period_end: boolean
        scheduled_plan_id: number | null
      }
      // Moving up a tier takes effect now. Any other change (and moving to Free) waits for the end of the term,
      // so the current plan stays as it is until then.
      const changedNow = updated.plan_id === plan.id && updated.plan_name === plan.name
      const changesAtEndOfTerm = updated.scheduled_plan_id === plan.id ||
        (plan.name === 'Free' && updated.cancels_at_period_end)
      if (
        typeof updated.id !== 'number' ||
        !(changedNow || changesAtEndOfTerm) ||
        !['Active', 'Cancelled', 'Expired'].includes(updated.status_name)
      ) {
        throw new Error('The admin API returned an unexpected subscription response.')
      }

      if (!changedNow) {
        toastService.info(`${updated.plan_name} continues until ${formatApiDate(updated.end_date)}, then moves to ${plan.name}.`, {
          title: 'Plan change scheduled',
        })
        setEditingSubscriptionId(null)
        return
      }

      setSubscriptions(current => (current ?? []).map(subscription =>
        subscription.id === editingSubscription.id
          ? {
            ...subscription,
            subscriptionId: updated.id,
            planId: updated.plan_id,
            plan: updated.plan_name,
            status: updated.status_name,
            expiryDate: formatApiDate(updated.end_date),
            expiryAt: updated.end_date,
            cycle: formatPlanCycle(plan.billing_interval, plan.interval_count),
            amount: formatPlanPrice(plan),
            amountValue: Number(plan.price),
          }
          : subscription,
      ))
      setUsers(current => (current ?? []).map(user =>
        user.id === editingSubscription.id
          ? { ...user, plan: updated.plan_name }
          : user,
      ))
      setEditingSubscriptionId(null)
    } catch (error) {
      setSubscriptionMutationError(error instanceof Error ? error.message : 'Unable to change subscription plan.')
    } finally {
      setIsSavingSubscription(false)
    }
  }

  const openUserEditor = (user: AdminUser) => {
    setEditingUserId(user.id)
    setDraftUserRole(user.role)
    setDraftUserStatus(user.status)
    setUserMutationError(null)
  }

  const saveUserChanges = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!editingUser) return

    const roleChanged = draftUserRole !== editingUser.role
    const statusChanged = draftUserStatus !== editingUser.status
    if (!roleChanged && !statusChanged) {
      setEditingUserId(null)
      return
    }

    setIsSavingUser(true)
    setUserMutationError(null)
    try {
      const accessToken = await acquireAdminAccessToken()
      const headers = {
        Accept: 'application/json',
        'Content-Type': 'application/json',
        Authorization: `Bearer ${accessToken}`,
      }

      const applyUserUpdate = (updated: AdminUserMutationResponse) => {
        setUsers(current => (current ?? []).map(user =>
          user.id === editingUser.id
            ? {
              ...user,
              role: updated.role === 'student' ? 'Student' : updated.role === 'teacher' ? 'Teacher' : 'Admin',
              status: updated.is_active ? 'Active' : 'Inactive',
            }
            : user,
        ))
      }

      if (roleChanged) {
        const response = await fetch(
          `${API_BASE_URL}${ADMIN_USERS_PATH}/${editingUser.userId}/role`,
          {
            method: 'PATCH',
            headers,
            body: JSON.stringify({ role: draftUserRole.toLowerCase() }),
          },
        )
        if (!response.ok) throw new Error(await getApiError(response))
        const updated: unknown = await response.json()
        if (
          !isAdminUserMutationResponse(updated) ||
          updated.id !== editingUser.userId ||
          updated.role !== draftUserRole.toLowerCase()
        ) {
          throw new Error('The admin API returned an unexpected user update response.')
        }
        applyUserUpdate(updated)
      }

      if (statusChanged) {
        const response = await fetch(
          `${API_BASE_URL}${ADMIN_USERS_PATH}/${editingUser.userId}/active-state`,
          {
            method: 'PATCH',
            headers,
            body: JSON.stringify({ is_active: draftUserStatus === 'Active' }),
          },
        )
        if (!response.ok) throw new Error(await getApiError(response))
        const updated: unknown = await response.json()
        if (
          !isAdminUserMutationResponse(updated) ||
          updated.id !== editingUser.userId ||
          updated.is_active !== (draftUserStatus === 'Active')
        ) {
          throw new Error('The admin API returned an unexpected user update response.')
        }
        applyUserUpdate(updated)
      }

      setEditingUserId(null)
    } catch (error) {
      setUserMutationError(error instanceof Error ? error.message : 'Unable to update this user.')
    } finally {
      setIsSavingUser(false)
    }
  }

  const closeAddUserDialog = () => {
    if (isCreatingUser) return

    setIsAddUserOpen(false)
    setCreateUserError(null)
  }

  const handleAddUserSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setCreateUserError(null)

    const account = instance.getActiveAccount() ?? accounts[0]
    if (!account) {
      setCreateUserError('Your signed-in account could not be found. Please sign in again.')
      return
    }

    setIsCreatingUser(true)
    try {
      let accessToken: string
      try {
        const token = await instance.acquireTokenSilent({ ...tokenRequest, account })
        accessToken = token.accessToken
      } catch (tokenError) {
        if (tokenError instanceof InteractionRequiredAuthError) {
          void instance.acquireTokenRedirect({ ...tokenRequest, account })
        }
        throw new Error('Unable to get an access token for the admin API. Please sign in again.', {
          cause: tokenError,
        })
      }

      const response = await fetch(`${API_BASE_URL}${ADMIN_USERS_PATH}`, {
        method: 'POST',
        headers: {
          Accept: 'application/json',
          'Content-Type': 'application/json',
          Authorization: `Bearer ${accessToken}`,
        },
        body: JSON.stringify({
          email: newUserEmail.trim(),
          first_name: newUserFirstName.trim(),
          last_name: newUserLastName.trim(),
          role: newUserRole,
        }),
      })
      if (!response.ok) throw new Error(await getApiError(response))

      const createdUser = (await response.json()) as PreregisteredUserResponse
      if (
        typeof createdUser.id !== 'number' ||
        typeof createdUser.email !== 'string' ||
        typeof createdUser.first_name !== 'string' ||
        typeof createdUser.last_name !== 'string'
      ) {
        throw new Error('The admin API returned an unexpected response when creating the user.')
      }

      const userResponse = await fetch(`${API_BASE_URL}${ADMIN_USERS_PATH}/${createdUser.id}`, {
        headers: {
          Accept: 'application/json',
          Authorization: `Bearer ${accessToken}`,
        },
      })
      if (!userResponse.ok) throw new Error(await getApiError(userResponse))

      const fetchedUser: unknown = await userResponse.json()
      if (!isAdminUserResponse(fetchedUser) || fetchedUser.id !== createdUser.id) {
        throw new Error('The admin API returned an unexpected response when fetching the created user.')
      }

      setUsers(current => [mapAdminUser(fetchedUser), ...(current ?? [])])
      setNewUserFirstName('')
      setNewUserLastName('')
      setNewUserEmail('')
      setNewUserRole('teacher')
      setIsAddUserOpen(false)
    } catch (error) {
      setCreateUserError(error instanceof Error ? error.message : 'Unable to create user.')
    } finally {
      setIsCreatingUser(false)
    }
  }

  return (
    <main className="admin-dashboard">
      <section className="admin-hero" aria-label="Platform overview">
        <div className="admin-hero-orb" />
        <p className="admin-hero-date">{currentDate}</p>
        <h1>Welcome back, {firstName}</h1>
        <p
          aria-live="polite"
          className="admin-hero-copy"
          role={platformHealth === 'unavailable' ? 'alert' : 'status'}
        >
          {platformHealth === 'checking'
            ? 'Checking platform health...'
            : platformHealth === 'healthy'
              ? 'Platform health is normal.'
              : 'Platform health check failed. The API or database may be unavailable.'}
        </p>
        <div className="admin-hero-summary">
          {[
            [dashboardMetrics?.overview.total_students.toLocaleString() ?? '—', 'Total Students'],
            [dashboardMetrics?.overview.total_teachers.toLocaleString() ?? '—', 'Teachers'],
            [formatAud(dashboardMetrics?.overview.mrr_aud), 'MRR'],
          ].map(([value, label]) => (
            <div key={label}>
              <p className="admin-hero-value">{value}</p>
              <p className="admin-hero-label">{label}</p>
            </div>
          ))}
        </div>
        {userLoadError && <p className="admin-hero-label" role="alert">{userLoadError}</p>}
      </section>

      <section className="admin-stat-grid" aria-label="Key platform statistics">
        <article className="admin-stat-card">
          <span className="admin-stat-icon" aria-hidden="true">💳</span>
          <p className="admin-stat-label">Active Subscriptions</p>
          <p className="admin-stat-value">{dashboardMetrics?.overview.active_subscriptions.toLocaleString() ?? '—'}</p>
          <p className="admin-stat-note">Currently active</p>
        </article>
        <article className="admin-stat-card">
          <span className="admin-stat-icon admin-stat-icon--green" aria-hidden="true">📉</span>
          <p className="admin-stat-label">Churn Rate</p>
          <p className="admin-stat-value">
            {dashboardMetrics ? formatPercent(dashboardMetrics.overview.churn_rate_percent) : '—'}
          </p>
          <p className="admin-stat-note">
            {churnChange === null || churnChange === undefined
              ? 'Change unavailable'
              : `${churnChange > 0 ? '+' : ''}${formatMetric(churnChange, { maximumFractionDigits: 1 })} pp vs previous period`}
          </p>
        </article>
        <article className="admin-stat-card">
          <span className="admin-stat-icon" aria-hidden="true">🎒</span>
          <p className="admin-stat-label">New Sign-ups</p>
          <button
            aria-haspopup="dialog"
            className="admin-stat-value admin-stat-value-button"
            disabled={!dashboardMetrics}
            onClick={() => setIsNewSignupsOpen(true)}
            type="button"
          >
            {dashboardMetrics?.overview.new_signups.toLocaleString() ?? '—'}
          </button>
          <p className="admin-stat-note">
            {dashboardMetrics ? `Last ${dashboardMetrics.period.window_days} days` : 'Loading period...'}
          </p>
        </article>
      </section>

      {isNewSignupsOpen && dashboardMetrics && (
        <div
          className="admin-modal-backdrop"
          onKeyDown={event => {
            if (event.key === 'Escape') setIsNewSignupsOpen(false)
          }}
          onClick={event => {
            if (event.target === event.currentTarget) setIsNewSignupsOpen(false)
          }}
        >
          <section
            aria-labelledby="admin-new-signups-dialog-title"
            aria-modal="true"
            className="admin-modal admin-signups-modal"
            role="dialog"
          >
            <div className="admin-signups-heading">
              <div>
                <h2 id="admin-new-signups-dialog-title">New sign-ups</h2>
                <p className="admin-modal-description">
                  Students who registered in the last {dashboardMetrics.period.window_days} days.
                </p>
              </div>
              <button
                aria-label="Close new sign-ups"
                autoFocus
                className="admin-text-button"
                onClick={() => setIsNewSignupsOpen(false)}
                type="button"
              >
                Close
              </button>
            </div>
            {users === null ? (
              <p role={userLoadError ? 'alert' : 'status'}>
                {userLoadError ?? 'Loading sign-ups...'}
              </p>
            ) : newSignupUsers.length === 0 ? (
              <p className="admin-modal-description">No matching sign-ups.</p>
            ) : (
              <div className="admin-table-scroll admin-signups-table-scroll">
                <table className="admin-table">
                  <thead>
                    <tr>
                      <th scope="col">ID</th>
                      <th scope="col">Name</th>
                      <th scope="col">Email</th>
                      <th scope="col">Plan</th>
                      <th scope="col">Signed up</th>
                    </tr>
                  </thead>
                  <tbody>
                    {newSignupUsers.map(user => (
                      <tr key={user.id}>
                        <td className="admin-mono">{user.id}</td>
                        <td className="admin-strong admin-nowrap">{user.name}</td>
                        <td className="admin-muted">{user.email}</td>
                        <td>{user.plan === '—'
                          ? <span className="admin-empty-value">—</span>
                          : <Badge label={user.plan} tone={user.plan === 'Premium' ? 'purple' : user.plan === 'Standard' ? 'blue' : 'gray'} />}
                        </td>
                        <td className="admin-muted admin-nowrap">{formatActivityDate(user.joinedAt)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </div>
      )}

      <div className="admin-tabs" role="tablist" aria-label="Admin dashboard sections">
        {tabs.map(({ id, label }) => (
          <button
            aria-selected={activeTab === id}
            className={`admin-tab${activeTab === id ? ' admin-tab--active' : ''}`}
            id={`admin-tab-${id}`}
            key={id}
            onClick={() => setActiveTab(id)}
            role="tab"
            type="button"
          >
            {label}
          </button>
        ))}
      </div>

      {activeTab === 'users' && (
        <section className="admin-panel" aria-labelledby="admin-tab-users" role="tabpanel">
          <div className="admin-panel-toolbar">
            <label className="admin-filter-label" htmlFor="admin-role-filter">Filter by role</label>
            <select
              className="admin-filter"
              id="admin-role-filter"
              onChange={event => {
                setFilterRole(event.target.value as 'All' | UserRole)
                setUserPage(0)
              }}
              value={filterRole}
            >
              <option>All</option>
              <option>Student</option>
              <option>Teacher</option>
              <option>Admin</option>
            </select>
            <label className="admin-filter-label" htmlFor="admin-user-search">Search users</label>
            <input
              className="admin-search"
              id="admin-user-search"
              onChange={event => {
                setUserSearch(event.target.value)
                setUserPage(0)
              }}
              placeholder="Search by ID or name"
              type="search"
              value={userSearch}
            />
            <label className="admin-filter-label" htmlFor="admin-user-page-size">Rows per page</label>
            <select
              className="admin-filter"
              id="admin-user-page-size"
              onChange={event => {
                setUserPageSize(Number(event.target.value) as (typeof USER_PAGE_SIZES)[number])
                setUserPage(0)
              }}
              value={userPageSize}
            >
              {USER_PAGE_SIZES.map(size => <option key={size} value={size}>{size}</option>)}
            </select>
            <span className="admin-user-count">{users === null ? '—' : filteredUsers.length} users</span>
            {userLoadError && <span role="alert">{userLoadError}</span>}
            <button
              className="admin-primary-button"
              onClick={() => {
                setCreateUserError(null)
                setIsAddUserOpen(true)
              }}
              type="button"
            >
              + Add User
            </button>
          </div>
          <div className="admin-table-scroll">
            <table className="admin-table">
              <thead>
                <tr>
                  {([
                    ['id', 'ID'],
                    ['name', 'Name'],
                    ['role', 'Role'],
                    ['email', 'Email'],
                    ['plan', 'Plan'],
                    ['status', 'Status'],
                    ['joined', 'Joined'],
                  ] as const).map(([key, heading]) => (
                    <th
                      aria-sort={userSort.key === key
                        ? userSort.direction === 'asc' ? 'ascending' : 'descending'
                        : 'none'}
                      className={userSort.key === key ? 'admin-table-sort-active' : undefined}
                      key={key}
                      scope="col"
                    >
                      <button
                        aria-label={`Sort by ${heading}${userSort.key === key ? `, currently ${userSort.direction === 'asc' ? 'ascending' : 'descending'}` : ''}`}
                        className="admin-sort-button"
                        onClick={() => toggleUserSort(key)}
                        type="button"
                      >
                        {heading}
                        <span aria-hidden="true">
                          {userSort.key === key ? userSort.direction === 'asc' ? ' ▲' : ' ▼' : ' ↕'}
                        </span>
                      </button>
                    </th>
                  ))}
                  <th scope="col" />
                </tr>
              </thead>
              <tbody>
                {users === null ? (
                  <tr><td colSpan={8}>{userLoadError ? 'Users could not be loaded.' : 'Loading users...'}</td></tr>
                ) : filteredUsers.length === 0 ? (
                  <tr><td colSpan={8}>No users match your search.</td></tr>
                ) : paginatedUsers.map(user => (
                  <tr key={user.id}>
                    <td className="admin-mono">{user.id}</td>
                    <td className="admin-strong admin-nowrap">{user.name}</td>
                    <td><Badge label={user.role} tone={user.role === 'Teacher' ? 'green' : 'blue'} /></td>
                    <td className="admin-muted admin-nowrap">{user.email}</td>
                    <td>{user.plan === '—'
                      ? <span className="admin-empty-value">—</span>
                      : <Badge label={user.plan} tone={user.plan === 'Premium' ? 'purple' : user.plan === 'Standard' ? 'blue' : 'gray'} />}
                    </td>
                    <td><Badge label={user.status} tone={user.status === 'Active' ? 'green' : 'gray'} /></td>
                    <td className="admin-muted admin-nowrap">{user.joined}</td>
                    <td>
                      <button
                        className="admin-text-button"
                        onClick={() => openUserEditor(user)}
                        type="button"
                      >
                        Edit
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {users !== null && filteredUsers.length > 0 && (
            <nav className="admin-user-pagination" aria-label="User table pages">
              <span className="admin-user-page-range">
                Showing {firstUserRow}–{lastUserRow} of {filteredUsers.length}
              </span>
              <div className="admin-user-page-controls">
                <button
                  aria-label="First page"
                  className="admin-page-button"
                  disabled={displayedUserPage === 0}
                  onClick={() => setUserPage(0)}
                  type="button"
                >
                  «
                </button>
                <button
                  aria-label="Previous page"
                  className="admin-page-button"
                  disabled={displayedUserPage === 0}
                  onClick={() => setUserPage(displayedUserPage - 1)}
                  type="button"
                >
                  ‹
                </button>
                <span className="admin-page-indicator">
                  Page {displayedUserPage + 1} of {userPageCount}
                </span>
                <button
                  aria-label="Next page"
                  className="admin-page-button"
                  disabled={displayedUserPage >= userPageCount - 1}
                  onClick={() => setUserPage(displayedUserPage + 1)}
                  type="button"
                >
                  ›
                </button>
                <button
                  aria-label="Last page"
                  className="admin-page-button"
                  disabled={displayedUserPage >= userPageCount - 1}
                  onClick={() => setUserPage(userPageCount - 1)}
                  type="button"
                >
                  »
                </button>
              </div>
            </nav>
          )}
        </section>
      )}

      {editingUser && (
        <div
          className="admin-modal-backdrop"
          onKeyDown={event => {
            if (event.key === 'Escape' && !isSavingUser) setEditingUserId(null)
          }}
          onClick={event => {
            if (event.target === event.currentTarget && !isSavingUser) setEditingUserId(null)
          }}
        >
          <section
            aria-labelledby="admin-edit-user-dialog-title"
            aria-modal="true"
            className="admin-modal"
            role="dialog"
          >
            <h2 id="admin-edit-user-dialog-title">Edit user</h2>
            <p className="admin-modal-description">Name and email address cannot be changed. Update the role or active status.</p>
            <form className="admin-add-user-form" onSubmit={saveUserChanges}>
              <div className="admin-form-field">
                <span>Name</span>
                <span className="admin-form-field-value">{editingUser.name}</span>
              </div>
              <div className="admin-form-field">
                <span>Email address</span>
                <span className="admin-form-field-value">{editingUser.email}</span>
              </div>
              <label className="admin-form-field" htmlFor="admin-edit-user-role">
                Role
                <select
                  disabled={isSavingUser}
                  id="admin-edit-user-role"
                  onChange={event => setDraftUserRole(event.target.value as UserRole)}
                  value={draftUserRole}
                >
                  <option>Student</option>
                  <option>Teacher</option>
                  <option>Admin</option>
                </select>
              </label>
              <label className="admin-form-field" htmlFor="admin-edit-user-status">
                Status
                <select
                  disabled={isSavingUser}
                  id="admin-edit-user-status"
                  onChange={event => setDraftUserStatus(event.target.value as AdminUser['status'])}
                  value={draftUserStatus}
                >
                  <option>Active</option>
                  <option>Inactive</option>
                </select>
              </label>
              <div className="admin-modal-actions">
                <button
                  className="admin-text-button"
                  disabled={isSavingUser}
                  onClick={() => setEditingUserId(null)}
                  type="button"
                >
                  Cancel
                </button>
                <button className="admin-primary-button" disabled={isSavingUser} type="submit">
                  {isSavingUser ? 'Saving…' : 'Save changes'}
                </button>
              </div>
              {userMutationError && <p className="admin-audit-error" role="alert">{userMutationError}</p>}
            </form>
          </section>
        </div>
      )}

      {isAddUserOpen && (
        <div
          className="admin-modal-backdrop"
          onKeyDown={event => {
            if (event.key === 'Escape') closeAddUserDialog()
          }}
          onClick={event => {
            if (event.target === event.currentTarget) closeAddUserDialog()
          }}
        >
          <section
            aria-labelledby="admin-add-user-dialog-title"
            aria-modal="true"
            className="admin-modal"
            role="dialog"
          >
            <h2 id="admin-add-user-dialog-title">Add user</h2>
            <p className="admin-modal-description">
              Preregister a Teacher or Admin. They can link their account by signing in with this email address.
            </p>
            <form className="admin-add-user-form" onSubmit={event => void handleAddUserSubmit(event)}>
              <label className="admin-form-field" htmlFor="admin-new-user-first-name">
                First name
                <input
                  autoComplete="given-name"
                  id="admin-new-user-first-name"
                  maxLength={50}
                  onChange={event => setNewUserFirstName(event.target.value)}
                  required
                  value={newUserFirstName}
                />
              </label>
              <label className="admin-form-field" htmlFor="admin-new-user-last-name">
                Last name
                <input
                  autoComplete="family-name"
                  id="admin-new-user-last-name"
                  maxLength={50}
                  onChange={event => setNewUserLastName(event.target.value)}
                  required
                  value={newUserLastName}
                />
              </label>
              <label className="admin-form-field" htmlFor="admin-new-user-email">
                Email address
                <input
                  autoComplete="email"
                  id="admin-new-user-email"
                  onChange={event => setNewUserEmail(event.target.value)}
                  required
                  type="email"
                  value={newUserEmail}
                />
              </label>
              <label className="admin-form-field" htmlFor="admin-new-user-role">
                Role
                <select
                  id="admin-new-user-role"
                  onChange={event => setNewUserRole(event.target.value as PreregisteredRole)}
                  value={newUserRole}
                >
                  <option value="teacher">Teacher</option>
                  <option value="admin">Admin</option>
                </select>
              </label>
              {createUserError && <p className="admin-modal-error" role="alert">{createUserError}</p>}
              <div className="admin-modal-actions">
                <button
                  className="admin-text-button"
                  disabled={isCreatingUser}
                  onClick={closeAddUserDialog}
                  type="button"
                >
                  Cancel
                </button>
                <button className="admin-primary-button" disabled={isCreatingUser} type="submit">
                  {isCreatingUser ? 'Creating...' : 'Create user'}
                </button>
              </div>
            </form>
          </section>
        </div>
      )}

      {activeTab === 'subscriptions' && (
        <div className="admin-section-stack" role="tabpanel" aria-labelledby="admin-tab-subscriptions">
          <section className="admin-panel">
            <div className="admin-panel-heading"><SectionTitle>Student Subscriptions</SectionTitle></div>
            <div className="admin-panel-toolbar">
              <label className="admin-filter-label" htmlFor="admin-subscription-plan-filter">Plan</label>
              <select
                className="admin-filter"
                id="admin-subscription-plan-filter"
                onChange={event => {
                  setFilterSubscriptionPlan(event.target.value as SubscriptionPlanFilter)
                  setSubscriptionPage(0)
                }}
                value={filterSubscriptionPlan}
              >
                <option>All</option>
                {subscriptionPlanNames.map(plan => <option key={plan}>{plan}</option>)}
              </select>
              <label className="admin-filter-label" htmlFor="admin-subscription-cycle-filter">Subscription Cycle</label>
              <select
                className="admin-filter"
                id="admin-subscription-cycle-filter"
                onChange={event => {
                  setFilterSubscriptionCycle(event.target.value as SubscriptionCycleFilter)
                  setSubscriptionPage(0)
                }}
                value={filterSubscriptionCycle}
              >
                <option>All</option>
                {subscriptionCycles.map(cycle => <option key={cycle}>{cycle}</option>)}
              </select>
              <label className="admin-filter-label" htmlFor="admin-subscription-student-search">Search students</label>
              <input
                className="admin-search"
                id="admin-subscription-student-search"
                onChange={event => {
                  setStudentSearch(event.target.value)
                  setSubscriptionPage(0)
                }}
                placeholder="Search by ID or name"
                type="search"
                value={studentSearch}
              />
              <label className="admin-filter-label" htmlFor="admin-subscription-page-size">Rows per page</label>
              <select
                className="admin-filter"
                id="admin-subscription-page-size"
                onChange={event => {
                  setSubscriptionPageSize(Number(event.target.value) as (typeof USER_PAGE_SIZES)[number])
                  setSubscriptionPage(0)
                }}
                value={subscriptionPageSize}
              >
                {USER_PAGE_SIZES.map(size => <option key={size} value={size}>{size}</option>)}
              </select>
            </div>
            <div className="admin-table-scroll">
              <table className="admin-table">
                <thead>
                  <tr>
                    {([
                      ['id', 'ID'],
                      ['name', 'Name'],
                      ['plan', 'Plan'],
                      ['status', 'Status'],
                      ['expiryDate', 'Expiry Date'],
                      ['cycle', 'Subscription Cycle'],
                      ['amount', 'Amount'],
                    ] as const).map(([key, heading]) => (
                      <th
                        aria-sort={subscriptionSort.key === key
                          ? subscriptionSort.direction === 'asc' ? 'ascending' : 'descending'
                          : 'none'}
                        className={subscriptionSort.key === key ? 'admin-table-sort-active' : undefined}
                        key={key}
                        scope="col"
                      >
                        <button
                          aria-label={`Sort by ${heading}${subscriptionSort.key === key ? `, currently ${subscriptionSort.direction === 'asc' ? 'ascending' : 'descending'}` : ''}`}
                          className="admin-sort-button"
                          onClick={() => toggleSubscriptionSort(key)}
                          type="button"
                        >
                          {heading}
                          <span aria-hidden="true">
                            {subscriptionSort.key === key
                              ? subscriptionSort.direction === 'asc' ? ' ▲' : ' ▼'
                              : ' ↕'}
                          </span>
                        </button>
                      </th>
                    ))}
                    <th scope="col">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {subscriptions === null ? (
                    <tr><td colSpan={8}>{subscriptionLoadError ? 'Subscriptions could not be loaded.' : 'Loading subscriptions...'}</td></tr>
                  ) : filteredSubscriptions.length === 0 ? (
                    <tr><td colSpan={8}>No subscriptions match your search and filters.</td></tr>
                  ) : paginatedSubscriptions.map(subscription => (
                    <tr key={subscription.id}>
                      <td className="admin-mono">{subscription.id}</td>
                      <td className="admin-strong admin-nowrap">{subscription.name}</td>
                      <td><Badge label={subscription.plan} tone={subscription.plan === 'Premium' ? 'purple' : subscription.plan === 'Standard' ? 'blue' : 'gray'} /></td>
                      <td><Badge label={subscription.status} tone={subscription.status === 'Active' ? 'green' : 'gray'} /></td>
                      <td className="admin-muted admin-nowrap">{subscription.expiryDate}</td>
                      <td className="admin-muted admin-nowrap">{subscription.cycle}</td>
                      <td className="admin-strong">{subscription.amount}</td>
                      <td className="admin-action-cell">
                        <button
                          className="admin-text-button"
                          onClick={() => openSubscriptionEditor(subscription)}
                          disabled={subscription.status !== 'Active'}
                          type="button"
                        >
                          Change
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {subscriptions !== null && filteredSubscriptions.length > 0 && (
              <nav className="admin-user-pagination" aria-label="Subscription table pages">
                <span className="admin-user-page-range">
                  Showing {firstSubscriptionRow}–{lastSubscriptionRow} of {filteredSubscriptions.length}
                </span>
                <div className="admin-user-page-controls">
                  <button
                    aria-label="First page"
                    className="admin-page-button"
                    disabled={displayedSubscriptionPage === 0}
                    onClick={() => setSubscriptionPage(0)}
                    type="button"
                  >
                    «
                  </button>
                  <button
                    aria-label="Previous page"
                    className="admin-page-button"
                    disabled={displayedSubscriptionPage === 0}
                    onClick={() => setSubscriptionPage(displayedSubscriptionPage - 1)}
                    type="button"
                  >
                    ‹
                  </button>
                  <span className="admin-page-indicator">
                    Page {displayedSubscriptionPage + 1} of {subscriptionPageCount}
                  </span>
                  <button
                    aria-label="Next page"
                    className="admin-page-button"
                    disabled={displayedSubscriptionPage >= subscriptionPageCount - 1}
                    onClick={() => setSubscriptionPage(displayedSubscriptionPage + 1)}
                    type="button"
                  >
                    ›
                  </button>
                  <button
                    aria-label="Last page"
                    className="admin-page-button"
                    disabled={displayedSubscriptionPage >= subscriptionPageCount - 1}
                    onClick={() => setSubscriptionPage(subscriptionPageCount - 1)}
                    type="button"
                  >
                    »
                  </button>
                </div>
              </nav>
            )}
          </section>

          <section className="admin-panel admin-plan-panel">
            <SectionTitle>Plan Distribution</SectionTitle>
            {planDistribution.map(plan => (
              <div className="admin-plan-row" key={plan.label}>
                <div className="admin-plan-label">
                  <span>{plan.label}</span>
                  <span className="admin-mono">{plan.count}</span>
                </div>
                <div className="admin-progress-track" role="progressbar" aria-label={plan.label} aria-valuemax={subscriptions?.length || 1} aria-valuemin={0} aria-valuenow={plan.count}>
                  <div style={{ width: `${subscriptions?.length ? (plan.count / subscriptions.length) * 100 : 0}%`, backgroundColor: plan.color }} />
                </div>
              </div>
            ))}
            {subscriptions === null && (
              <p role={subscriptionLoadError ? 'alert' : 'status'}>
                {subscriptionLoadError ?? 'Loading subscription plans...'}
              </p>
            )}
          </section>
        </div>
      )}

      {editingSubscription && (
        <div
          className="admin-modal-backdrop"
          onKeyDown={event => {
            if (event.key === 'Escape') setEditingSubscriptionId(null)
          }}
          onClick={event => {
            if (event.target === event.currentTarget) setEditingSubscriptionId(null)
          }}
        >
          <section
            aria-labelledby="admin-subscription-dialog-title"
            aria-modal="true"
            className="admin-modal"
            role="dialog"
          >
            <h2 id="admin-subscription-dialog-title">Change subscription</h2>
            <p className="admin-modal-user">{editingSubscription.name}</p>
            <label className="admin-modal-field" htmlFor="admin-subscription-plan">
              <span>Plan</span>
              <select
                className="admin-filter"
                id="admin-subscription-plan"
                onChange={event => setDraftPlanId(event.target.value)}
                value={draftPlanId}
              >
                {!subscriptionPlans.some(plan => plan.id === editingSubscription.planId) && (
                  <option value={String(editingSubscription.planId)} disabled>
                    {editingSubscription.plan} (inactive)
                  </option>
                )}
                {subscriptionPlans.map(plan => (
                  <option key={plan.id} value={String(plan.id)}>
                    {plan.name} ({formatPlanCycle(plan.billing_interval, plan.interval_count)})
                  </option>
                ))}
              </select>
              <Badge
                label={selectedDraftPlan?.name ?? editingSubscription.plan}
                tone={selectedDraftPlan?.name === 'Premium' ? 'purple' : selectedDraftPlan?.name === 'Standard' ? 'blue' : 'gray'}
              />
            </label>
            <div className="admin-modal-field admin-modal-amount">
              <span>Amount</span>
              <output>
                {selectedDraftPlan ? formatPlanPrice(selectedDraftPlan) : '—'}
              </output>
            </div>
            {subscriptionMutationError && <p className="admin-modal-error" role="alert">{subscriptionMutationError}</p>}
            <div className="admin-modal-actions">
              <button
                className="admin-text-button"
                onClick={() => setEditingSubscriptionId(null)}
                disabled={isSavingSubscription}
                type="button"
              >
                Cancel
              </button>
              <button
                className="admin-primary-button"
                onClick={() => void saveSubscriptionChanges()}
                disabled={isSavingSubscription || !selectedDraftPlan || selectedDraftPlan.id === editingSubscription.planId}
                type="button"
              >
                {isSavingSubscription ? 'Saving...' : 'Save changes'}
              </button>
            </div>
          </section>
        </div>
      )}

      {activeTab === 'metrics' && (
        <div className="admin-metrics-grid" role="tabpanel" aria-labelledby="admin-tab-metrics">
          {metricsLoadError && (
            <p className="admin-chart-footnote" role="alert">
              Dashboard metrics could not be loaded: {metricsLoadError}
            </p>
          )}
          {isLoadingMetrics && (
            <p className="admin-chart-footnote" role="status">Loading dashboard metrics...</p>
          )}
          <section className="admin-panel">
            <SectionTitle>Exam-Active Students (Monthly)</SectionTitle>
            <Chart
              data={metricSeries.map(({ month, students }) => ({ label: month, value: students }))}
              color="#7c3aedaa"
              formatValue={value => value.toLocaleString()}
            />
          </section>
          <section className="admin-panel">
            <SectionTitle>MRR (AUD)</SectionTitle>
            <Chart
              data={metricSeries.map(({ month, mrr }) => ({ label: month, value: mrr }))}
              color="#059669aa"
              formatValue={value => formatAud(value)}
            />
          </section>
          <section className="admin-panel">
            <SectionTitle>Disputed Responses (Monthly)</SectionTitle>
            <Chart
              data={metricSeries.map(({ month, disputes }) => ({ label: month, value: disputes }))}
              color="#dc2626aa"
              formatValue={value => value.toLocaleString()}
            />
            <p className="admin-chart-footnote">
              Resolution rate: {formatPercent(dashboardMetrics?.key_metrics.resolution_rate_percent)}
            </p>
          </section>
          <section className="admin-panel">
            <SectionTitle>Key Metrics</SectionTitle>
            <div className="admin-key-metrics">
              {[
                ['Avg Exam Completion', formatDuration(dashboardMetrics?.key_metrics.average_exam_completion_seconds ?? null), 'purple'],
                ['Submissions/User', dashboardMetrics?.key_metrics.submissions_per_active_student_per_week == null
                  ? 'N/A'
                  : `${formatMetric(dashboardMetrics.key_metrics.submissions_per_active_student_per_week, { maximumFractionDigits: 1 })}/wk`, 'purple'],
                ['NPS', formatMetric(dashboardMetrics?.key_metrics.nps_score), 'green'],
                ['Avg Band Score', formatMetric(dashboardMetrics?.key_metrics.average_band_score, { maximumFractionDigits: 1 }), 'blue'],
                ['Dispute Rate', formatPercent(dashboardMetrics?.key_metrics.dispute_rate_percent), 'red'],
              ].map(([label, value, tone]) => (
                <div className="admin-key-metric" key={label}>
                  <p className={`admin-key-metric-value admin-key-metric-value--${tone}`}>{value}</p>
                  <p className="admin-key-metric-label">{label}</p>
                </div>
              ))}
            </div>
          </section>
        </div>
      )}

      {activeTab === 'audit' && (
        <section className="admin-panel" aria-labelledby="admin-tab-audit" role="tabpanel">
          <form
            className="admin-panel-toolbar admin-audit-toolbar"
            onSubmit={event => {
              event.preventDefault()
              void displayActivity(event.currentTarget)
            }}
          >
            <div className="admin-audit-row admin-audit-row--filters">
              <div className="admin-audit-inline-field">
                <label className="admin-filter-label" htmlFor="admin-activity-table">Table</label>
                <select
                  className="admin-filter"
                  disabled={isLoadingActivity || isDownloadingActivityReport}
                  id="admin-activity-table"
                  name="table"
                  onChange={event => {
                    setActivityTable(event.target.value)
                    resetDisplayedActivity()
                  }}
                  value={activityTable}
                >
                  <option value="">All tables</option>
                  {ACTIVITY_TABLES.map(table => (
                    <option key={table.value} value={table.value}>{table.label}</option>
                  ))}
                </select>
              </div>
              <div className="admin-audit-inline-field">
                <label className="admin-filter-label" htmlFor="admin-activity-actor">Actor ID</label>
                <select
                  className="admin-filter admin-activity-actor"
                  disabled={isLoadingActivity || isDownloadingActivityReport}
                  id="admin-activity-actor"
                  name="actorId"
                  onChange={event => {
                    setActivityActorId(event.target.value)
                    resetDisplayedActivity()
                  }}
                  value={activityActorId}
                >
                  <option value="">All actors</option>
                  {[...(users ?? [])]
                    .sort((left, right) => left.name.localeCompare(right.name))
                    .map(user => (
                      <option key={user.userId} value={user.userId}>
                        {user.name} (ID: {user.userId})
                      </option>
                    ))}
                </select>
              </div>
              <label className="admin-system-filter" htmlFor="admin-activity-system">
                <input
                  checked={includeSystemActivity}
                  disabled={isLoadingActivity || isDownloadingActivityReport}
                  id="admin-activity-system"
                  name="includeSystem"
                  onChange={event => {
                    setIncludeSystemActivity(event.target.checked)
                    resetDisplayedActivity()
                  }}
                  type="checkbox"
                />
                Include system events
              </label>
            </div>
            <div className="admin-audit-row admin-audit-period-row">
              <span className="admin-filter-label">Period</span>
              <div aria-label="Activity period" className="admin-audit-period-options" role="group">
                {([
                  ['7', '7 days'],
                  ['30', '30 days'],
                  ['90', '90 days'],
                  ['all', 'All Dates'],
                  ['manual', 'Manual'],
                ] as const).map(([period, label]) => (
                  <button
                    aria-pressed={activityPeriod === period}
                    className={`admin-period-button${activityPeriod === period ? ' admin-period-button--active' : ''}`}
                    disabled={isLoadingActivity || isDownloadingActivityReport}
                    key={period}
                    onClick={() => {
                      setActivityPeriod(period)
                      setActivitySinceDate('')
                      setActivitySinceTime('')
                      setActivityUntilDate('')
                      setActivityUntilTime('')
                      resetDisplayedActivity()
                    }}
                    type="button"
                  >
                    {label}
                  </button>
                ))}
              </div>
              <input name="period" type="hidden" value={activityPeriod} />
            </div>
            {activityPeriod === 'manual' && (
              <>
                <div className="admin-audit-row">
                  <div className="admin-audit-date-group">
                    <span className="admin-filter-label">Since (inclusive)</span>
                    <div className="admin-audit-date-fields">
                      <label className="admin-sr-only" htmlFor="admin-activity-since-date">Since date</label>
                      <input
                        className="admin-filter admin-activity-date"
                        disabled={isLoadingActivity || isDownloadingActivityReport}
                        id="admin-activity-since-date"
                        name="sinceDate"
                        onInput={event => {
                          setActivitySinceDate(event.currentTarget.value)
                          resetDisplayedActivity()
                        }}
                        type="date"
                        value={activitySinceDate}
                      />
                      <label className="admin-sr-only" htmlFor="admin-activity-since-time">Since time</label>
                      <input
                        className="admin-filter admin-activity-time"
                        disabled={isLoadingActivity || isDownloadingActivityReport}
                        id="admin-activity-since-time"
                        name="sinceTime"
                        onInput={event => {
                          setActivitySinceTime(event.currentTarget.value)
                          resetDisplayedActivity()
                        }}
                        type="time"
                        value={activitySinceTime}
                      />
                    </div>
                  </div>
                </div>
                <div className="admin-audit-row">
                  <div className="admin-audit-date-group">
                    <span className="admin-filter-label">Until (exclusive)</span>
                    <div className="admin-audit-date-fields">
                      <label className="admin-sr-only" htmlFor="admin-activity-until-date">Until date</label>
                      <input
                        className="admin-filter admin-activity-date"
                        disabled={isLoadingActivity || isDownloadingActivityReport}
                        id="admin-activity-until-date"
                        name="untilDate"
                        onInput={event => {
                          setActivityUntilDate(event.currentTarget.value)
                          resetDisplayedActivity()
                        }}
                        type="date"
                        value={activityUntilDate}
                      />
                      <label className="admin-sr-only" htmlFor="admin-activity-until-time">Until time</label>
                      <input
                        className="admin-filter admin-activity-time"
                        disabled={isLoadingActivity || isDownloadingActivityReport}
                        id="admin-activity-until-time"
                        name="untilTime"
                        onInput={event => {
                          setActivityUntilTime(event.currentTarget.value)
                          resetDisplayedActivity()
                        }}
                        type="time"
                        value={activityUntilTime}
                      />
                    </div>
                  </div>
                </div>
              </>
            )}
            <div className="admin-audit-row">
              <div className="admin-audit-inline-field">
                <label className="admin-filter-label" htmlFor="admin-activity-page-size">Maximum Events Display</label>
                <select
                  className="admin-filter"
                  disabled={isLoadingActivity || isDownloadingActivityReport}
                  id="admin-activity-page-size"
                  onChange={event => {
                    const pageSize = ACTIVITY_PAGE_SIZES.find(
                      size => size === Number(event.target.value),
                    )
                    if (pageSize !== undefined) {
                      setActivityPageSize(pageSize)
                      resetDisplayedActivity()
                    }
                  }}
                  value={activityPageSize}
                >
                  {ACTIVITY_PAGE_SIZES.map(size => (
                    <option key={size} value={size}>{size}</option>
                  ))}
                </select>
              </div>
            </div>
            <div className="admin-audit-row">
              <div className="admin-audit-actions">
                <button
                  className="admin-primary-button"
                  disabled={isLoadingActivity || isDownloadingActivityReport}
                  type="submit"
                >
                  {isLoadingActivity ? 'Loading…' : 'Display'}
                </button>
                <button
                  className="admin-primary-button"
                  disabled={isDownloadingActivityReport || isLoadingActivity}
                  onClick={event => void downloadActivityReport(event.currentTarget.form)}
                  type="button"
                >
                  {isDownloadingActivityReport ? 'Generating…' : 'Generate PDF Report'}
                </button>
              </div>
            </div>
          </form>
          <div className="admin-audit-status" aria-live="polite">
            {activityLoadError && <p className="admin-audit-error" role="alert">{activityLoadError}</p>}
            {activityReportError && <p className="admin-audit-error" role="alert">{activityReportError}</p>}
            {activityItems && (
              <p>{activityItems.length} matching event{activityItems.length === 1 ? '' : 's'} displayed.</p>
            )}
          </div>
          <div className="admin-table-scroll">
            <table className="admin-table">
              <thead>
                <tr>
                  {['Event', 'Actor', 'Subject', 'Table', 'Time'].map(heading => (
                    <th key={heading} scope="col">{heading}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {activityItems?.map(item => (
                  <tr key={item.id}>
                    <td className="admin-strong">{item.message}</td>
                    <td>{item.actor ? `${item.actor.first_name} ${item.actor.last_name} (#${item.actor.user_id})` : 'System'}</td>
                    <td>{item.subject ? `${item.subject.first_name} ${item.subject.last_name}` : '—'}</td>
                    <td className="admin-mono">{item.table}</td>
                    <td className="admin-muted admin-nowrap">{formatActivityDate(item.logged_at)}</td>
                  </tr>
                ))}
                {!isLoadingActivity && !activityLoadError && activityItems?.length === 0 && (
                  <tr><td className="admin-muted" colSpan={5}>No matching activities.</td></tr>
                )}
                {activityItems === null && !isLoadingActivity && !activityLoadError && (
                  <tr><td className="admin-muted" colSpan={5}>Choose filters and click Display to view matching activity.</td></tr>
                )}
              </tbody>
            </table>
          </div>
          {hasMoreActivity && activityItems && (
            <div className="admin-audit-pagination">
              <button
                className="admin-text-button"
                disabled={isLoadingActivity}
                onClick={() => void displayActivity(null, activityItems.length, true)}
                type="button"
              >
                {isLoadingActivity ? 'Loading…' : 'Load more'}
              </button>
            </div>
          )}
        </section>
      )}
    </main>
  )
}

export default AdminDashboard
