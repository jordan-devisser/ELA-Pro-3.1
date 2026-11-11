import { useEffect, useState, type FormEvent } from 'react'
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

interface AdminUser {
  id: string
  name: string
  role: UserRole
  email: string
  plan: string
  status: 'Active' | 'Inactive'
  joined: string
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
  cycle: string
  amount: string
}

interface AuditEntry {
  id: string
  event: string
  actor: string
  target: string
  time: string
  type: 'user' | 'billing' | 'data' | 'auth'
}

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000'
const ADMIN_USERS_PATH = '/api/v1/admin/users'
const SUBSCRIPTION_PLANS_PATH = '/api/v1/admin/subscription-plans'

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

const auditEntries: AuditEntry[] = [
  { id: 'a1', event: 'User account created', actor: 'admin@elapro.com', target: 'p.nair@elapro.com', time: '10:42 AM', type: 'user' },
  { id: 'a2', event: 'Subscription upgraded to Pro', actor: 'system', target: 'maya.o@email.com', time: '9:15 AM', type: 'billing' },
  { id: 'a3', event: 'User account deactivated', actor: 'admin@elapro.com', target: 'c.mendez@email.com', time: 'Yesterday 4:02 PM', type: 'user' },
  { id: 'a4', event: 'Bulk export: all submissions', actor: 'admin@elapro.com', target: '—', time: 'Yesterday 2:30 PM', type: 'data' },
  { id: 'a5', event: 'Subscription cancelled', actor: 'system', target: 'james.f@email.com', time: 'Jul 20, 2026', type: 'billing' },
  { id: 'a6', event: 'Password reset triggered', actor: 'admin@elapro.com', target: 'sy.park@email.com', time: 'Jul 19, 2026', type: 'auth' },
]

const auditIcons: Record<AuditEntry['type'], string> = {
  user: '👤',
  billing: '💳',
  data: '📦',
  auth: '🔑',
}

const tabs: { id: AdminTab; label: string }[] = [
  { id: 'users', label: 'User Management' },
  { id: 'subscriptions', label: 'Subscriptions' },
  { id: 'metrics', label: 'Site Metrics' },
  { id: 'audit', label: 'Audit Log' },
]

const activeUserData = [
  { value: 820, label: 'Feb' },
  { value: 910, label: 'Mar' },
  { value: 980, label: 'Apr' },
  { value: 1050, label: 'May' },
  { value: 1180, label: 'Jun' },
  { value: 1310, label: 'Jul' },
]

const revenueData = [
  { value: 9200, label: 'Feb' },
  { value: 10800, label: 'Mar' },
  { value: 12100, label: 'Apr' },
  { value: 14300, label: 'May' },
  { value: 16700, label: 'Jun' },
  { value: 18400, label: 'Jul' },
]

const disputeData = [
  { value: 3, label: 'Feb' },
  { value: 5, label: 'Mar' },
  { value: 4, label: 'Apr' },
  { value: 7, label: 'May' },
  { value: 6, label: 'Jun' },
  { value: 9, label: 'Jul' },
]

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
  const maximum = Math.max(...data.map(item => item.value))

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
  const [filterRole, setFilterRole] = useState<'All' | UserRole>('All')
  const [users, setUsers] = useState<AdminUser[] | null>(null)
  const [studentCount, setStudentCount] = useState<number | null>(null)
  const [teacherCount, setTeacherCount] = useState<number | null>(null)
  const [activeSubscriptionCount, setActiveSubscriptionCount] = useState<number | null>(null)
  const [userLoadError, setUserLoadError] = useState<string | null>(null)
  const [subscriptionLoadError, setSubscriptionLoadError] = useState<string | null>(null)
  const [editingUserId, setEditingUserId] = useState<string | null>(null)
  const [draftUserName, setDraftUserName] = useState('')
  const [draftUserRole, setDraftUserRole] = useState<UserRole>('Student')
  const [draftUserEmail, setDraftUserEmail] = useState('')
  const [draftUserStatus, setDraftUserStatus] = useState<AdminUser['status']>('Active')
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
  const currentDate = new Intl.DateTimeFormat(undefined, {
    weekday: 'long',
    month: 'long',
    day: 'numeric',
    year: 'numeric',
  }).format(new Date())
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
  const subscriptionPlanNames = Array.from(new Set([
    ...subscriptionPlans.map(plan => plan.name),
    ...(subscriptions ?? []).map(subscription => subscription.plan),
  ]))
  const subscriptionCycles = Array.from(new Set((subscriptions ?? []).map(subscription => subscription.cycle)))
  const planDistribution = subscriptionPlanNames.map((name, index) => ({
    label: name,
    count: (subscriptions ?? []).filter(subscription => subscription.plan === name).length,
    color: ['#7c3aed', '#a78bfa', '#ddd6fe', '#059669', '#2563eb'][index % 5],
  }))
  const selectedDraftPlan = subscriptionPlans.find(plan => String(plan.id) === draftPlanId)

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
            cycle: plan ? formatPlanCycle(plan.billing_interval, plan.interval_count) : '—',
            amount: plan ? formatPlanPrice(plan) : '—',
          }]
        })

        if (isCurrent) {
          setStudentCount(adminUsers.filter(user => user.role === 'student').length)
          setTeacherCount(adminUsers.filter(user => user.role === 'teacher').length)
          setActiveSubscriptionCount(
            adminUsers.filter(user => user.subscription?.status_name === 'Active').length,
          )
          setUsers(adminUsers.map(user => ({
            id: `USR-${String(user.id).padStart(3, '0')}`,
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
          })))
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
            cycle: formatPlanCycle(plan.billing_interval, plan.interval_count),
            amount: formatPlanPrice(plan),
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
    setDraftUserName(user.name)
    setDraftUserRole(user.role)
    setDraftUserEmail(user.email)
    setDraftUserStatus(user.status)
  }

  const saveUserChanges = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!editingUserId) return

    setUsers(current => (current ?? []).map(user =>
      user.id === editingUserId
        ? {
          ...user,
          name: draftUserName.trim(),
          role: draftUserRole,
          email: draftUserEmail.trim(),
          status: draftUserStatus,
        }
        : user,
    ))
    setSubscriptions(current => (current ?? []).map(subscription =>
      subscription.id === editingUserId
        ? { ...subscription, name: draftUserName.trim() }
        : subscription,
    ))
    setEditingUserId(null)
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

      const joined = new Intl.DateTimeFormat(undefined, {
        month: 'short',
        day: 'numeric',
        year: 'numeric',
      }).format(new Date())
      setUsers(current => [{
        id: `USR-${String(createdUser.id).padStart(3, '0')}`,
        name: `${createdUser.first_name} ${createdUser.last_name}`,
        role: createdUser.role === 'teacher' ? 'Teacher' : 'Admin',
        email: createdUser.email,
        plan: ' ',
        status: createdUser.is_active ? 'Active' : 'Inactive',
        joined,
      }, ...(current ?? [])])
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
        <p className="admin-hero-copy">Platform health is normal.</p>
        <div className="admin-hero-summary">
          {[[studentCount?.toLocaleString() ?? '—', 'Total Students'], [teacherCount?.toLocaleString() ?? '—', 'Teachers'], ['$18.4K', 'MRR']].map(([value, label]) => (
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
          <p className="admin-stat-value">{activeSubscriptionCount?.toLocaleString() ?? '—'}</p>
          <p className="admin-stat-note">Currently active</p>
        </article>
        <article className="admin-stat-card">
          <span className="admin-stat-icon admin-stat-icon--green" aria-hidden="true">📉</span>
          <p className="admin-stat-label">Churn Rate</p>
          <p className="admin-stat-value">2.1%</p>
          <p className="admin-stat-note">↓ 0.4% vs last month</p>
        </article>
        <article className="admin-stat-card">
          <span className="admin-stat-icon" aria-hidden="true">🎒</span>
          <p className="admin-stat-label">New Sign-ups</p>
          <p className="admin-stat-value">83</p>
          <p className="admin-stat-note">Last 30 days</p>
        </article>
      </section>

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
              onChange={event => setFilterRole(event.target.value as 'All' | UserRole)}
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
              onChange={event => setUserSearch(event.target.value)}
              placeholder="Search by ID or name"
              type="search"
              value={userSearch}
            />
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
                  {['ID', 'Name', 'Role', 'Email', 'Plan', 'Status', 'Joined', ''].map(heading => (
                    <th key={heading} scope="col">{heading}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {users === null ? (
                  <tr><td colSpan={8}>{userLoadError ? 'Users could not be loaded.' : 'Loading users...'}</td></tr>
                ) : filteredUsers.length === 0 ? (
                  <tr><td colSpan={8}>No users match your search.</td></tr>
                ) : filteredUsers.map(user => (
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
        </section>
      )}

      {editingUser && (
        <div
          className="admin-modal-backdrop"
          onKeyDown={event => {
            if (event.key === 'Escape') setEditingUserId(null)
          }}
          onClick={event => {
            if (event.target === event.currentTarget) setEditingUserId(null)
          }}
        >
          <section
            aria-labelledby="admin-edit-user-dialog-title"
            aria-modal="true"
            className="admin-modal"
            role="dialog"
          >
            <h2 id="admin-edit-user-dialog-title">Edit user</h2>
            <p className="admin-modal-description">Update this user's account details.</p>
            <form className="admin-add-user-form" onSubmit={saveUserChanges}>
              <label className="admin-form-field" htmlFor="admin-edit-user-name">
                Name
                <input
                  autoComplete="name"
                  id="admin-edit-user-name"
                  maxLength={101}
                  onChange={event => setDraftUserName(event.target.value)}
                  required
                  value={draftUserName}
                />
              </label>
              <label className="admin-form-field" htmlFor="admin-edit-user-role">
                Role
                <select
                  id="admin-edit-user-role"
                  onChange={event => setDraftUserRole(event.target.value as UserRole)}
                  value={draftUserRole}
                >
                  <option>Student</option>
                  <option>Teacher</option>
                  <option>Admin</option>
                </select>
              </label>
              <label className="admin-form-field" htmlFor="admin-edit-user-email">
                Email address
                <input
                  autoComplete="email"
                  id="admin-edit-user-email"
                  onChange={event => setDraftUserEmail(event.target.value)}
                  required
                  type="email"
                  value={draftUserEmail}
                />
              </label>
              <label className="admin-form-field" htmlFor="admin-edit-user-status">
                Status
                <select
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
                  onClick={() => setEditingUserId(null)}
                  type="button"
                >
                  Cancel
                </button>
                <button className="admin-primary-button" type="submit">
                  Save changes
                </button>
              </div>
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
                onChange={event => setFilterSubscriptionPlan(event.target.value as SubscriptionPlanFilter)}
                value={filterSubscriptionPlan}
              >
                <option>All</option>
                {subscriptionPlanNames.map(plan => <option key={plan}>{plan}</option>)}
              </select>
              <label className="admin-filter-label" htmlFor="admin-subscription-cycle-filter">Subscription Cycle</label>
              <select
                className="admin-filter"
                id="admin-subscription-cycle-filter"
                onChange={event => setFilterSubscriptionCycle(event.target.value as SubscriptionCycleFilter)}
                value={filterSubscriptionCycle}
              >
                <option>All</option>
                {subscriptionCycles.map(cycle => <option key={cycle}>{cycle}</option>)}
              </select>
              <label className="admin-filter-label" htmlFor="admin-subscription-student-search">Search students</label>
              <input
                className="admin-search"
                id="admin-subscription-student-search"
                onChange={event => setStudentSearch(event.target.value)}
                placeholder="Search by ID or name"
                type="search"
                value={studentSearch}
              />
            </div>
            <div className="admin-table-scroll">
              <table className="admin-table">
                <thead>
                  <tr>
                    {['ID', 'Name', 'Plan', 'Status', 'Expiry Date', 'Subscription Cycle', 'Amount', 'Actions'].map(heading => (
                      <th key={heading} scope="col">{heading}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {subscriptions === null ? (
                    <tr><td colSpan={8}>{subscriptionLoadError ? 'Subscriptions could not be loaded.' : 'Loading subscriptions...'}</td></tr>
                  ) : filteredSubscriptions.length === 0 ? (
                    <tr><td colSpan={8}>No subscriptions match your search and filters.</td></tr>
                  ) : filteredSubscriptions.map(subscription => (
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
          <section className="admin-panel">
            <SectionTitle>Monthly Active Users</SectionTitle>
            <Chart data={activeUserData} color="#7c3aedaa" formatValue={value => String(value)} />
          </section>
          <section className="admin-panel">
            <SectionTitle>Revenue (MRR)</SectionTitle>
            <Chart data={revenueData} color="#059669aa" formatValue={value => `$${Math.round(value / 1000)}K`} />
          </section>
          <section className="admin-panel">
            <SectionTitle>Disputed Responses (Monthly)</SectionTitle>
            <Chart data={disputeData} color="#dc2626aa" formatValue={value => String(value)} />
            <p className="admin-chart-footnote">Total disputes this month: 9 · Resolution rate: 89%</p>
          </section>
          <section className="admin-panel">
            <SectionTitle>Key Metrics</SectionTitle>
            <div className="admin-key-metrics">
              {[
                ['Avg Session', '18m 24s', 'purple'],
                ['Submissions/User', '3.2/wk', 'purple'],
                ['Churn Rate', '2.1%', 'green'],
                ['NPS Score', '74', 'green'],
                ['Avg Band Score', '6.6', 'blue'],
                ['Dispute Rate', '0.7%', 'red'],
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
          <div className="admin-table-scroll">
            <table className="admin-table">
              <thead>
                <tr>
                  {['Type', 'Event', 'Actor', 'Target', 'Time'].map(heading => (
                    <th key={heading} scope="col">{heading}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {auditEntries.map(entry => (
                  <tr key={entry.id}>
                    <td><span aria-label={entry.type} role="img">{auditIcons[entry.type]}</span></td>
                    <td className="admin-strong">{entry.event}</td>
                    <td className="admin-mono">{entry.actor}</td>
                    <td className="admin-mono">{entry.target}</td>
                    <td className="admin-muted admin-nowrap">{entry.time}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </main>
  )
}

export default AdminDashboard
