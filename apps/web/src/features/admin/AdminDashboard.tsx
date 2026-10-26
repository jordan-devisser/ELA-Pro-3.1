import { useState } from 'react'

import './AdminDashboard.css'

interface AdminDashboardProps {
  firstName: string
  userID: number
}

type AdminTab = 'users' | 'subscriptions' | 'metrics' | 'audit'
type UserRole = 'Student' | 'Teacher'

interface AdminUser {
  id: string
  name: string
  role: UserRole
  email: string
  plan: string
  status: 'Active' | 'Inactive'
  joined: string
}

interface AuditEntry {
  id: string
  event: string
  actor: string
  target: string
  time: string
  type: 'user' | 'billing' | 'data' | 'auth'
}

const users: AdminUser[] = [
  { id: 'USR-001', name: 'Maya Okafor', role: 'Student', email: 'maya.o@email.com', plan: 'Pro', status: 'Active', joined: 'Jan 12, 2026' },
  { id: 'USR-002', name: 'Dr. Liang Chen', role: 'Teacher', email: 'l.chen@elapro.com', plan: '—', status: 'Active', joined: 'Sep 1, 2025' },
  { id: 'USR-003', name: 'James Fitzgerald', role: 'Student', email: 'james.f@email.com', plan: 'Basic', status: 'Active', joined: 'Mar 3, 2026' },
  { id: 'USR-004', name: 'Seo-Yeon Park', role: 'Student', email: 'sy.park@email.com', plan: 'Pro', status: 'Active', joined: 'Feb 18, 2026' },
  { id: 'USR-005', name: 'Ms. Priya Nair', role: 'Teacher', email: 'p.nair@elapro.com', plan: '—', status: 'Active', joined: 'Sep 1, 2025' },
  { id: 'USR-006', name: 'Carlos Mendez', role: 'Student', email: 'c.mendez@email.com', plan: 'Basic', status: 'Inactive', joined: 'Apr 7, 2026' },
]

const subscriptions = [
  { name: 'Maya Okafor', plan: 'Pro', status: 'Active', date: 'Aug 22, 2026', amount: '$29/mo' },
  { name: 'James Fitzgerald', plan: 'Basic', status: 'Active', date: 'Aug 3, 2026', amount: '$9/mo' },
  { name: 'Seo-Yeon Park', plan: 'Pro', status: 'Active', date: 'Aug 18, 2026', amount: '$29/mo' },
  { name: 'Carlos Mendez', plan: 'Basic', status: 'Cancelled', date: '—', amount: '$9/mo' },
]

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

function AdminDashboard({ firstName, userID }: AdminDashboardProps) {
  const [activeTab, setActiveTab] = useState<AdminTab>('users')
  const [filterRole, setFilterRole] = useState<'All' | UserRole>('All')
  const filteredUsers = users.filter(user => filterRole === 'All' || user.role === filterRole)
  const currentDate = new Intl.DateTimeFormat(undefined, {
    weekday: 'long',
    month: 'long',
    day: 'numeric',
    year: 'numeric',
  }).format(new Date())

  return (
    <main className="admin-dashboard">
      <section className="admin-hero" aria-label="Platform overview">
        <div className="admin-hero-orb" />
        <p className="admin-hero-date">{currentDate}</p>
        <h1>ELA Pro — Admin Console</h1>
        <p className="admin-hero-copy">
          Welcome, {firstName} (ID: {userID}). Platform health is normal.
        </p>
        <div className="admin-hero-summary">
          {[['1,397', 'Total Students'], ['14', 'Teachers'], ['$18.4K', 'MRR']].map(([value, label]) => (
            <div key={label}>
              <p className="admin-hero-value">{value}</p>
              <p className="admin-hero-label">{label}</p>
            </div>
          ))}
        </div>
      </section>

      <section className="admin-stat-grid" aria-label="Key platform statistics">
        <article className="admin-stat-card">
          <span className="admin-stat-icon" aria-hidden="true">💳</span>
          <p className="admin-stat-label">Active Subscriptions</p>
          <p className="admin-stat-value">1,204</p>
          <p className="admin-stat-note">+47 this month</p>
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
            </select>
            <span className="admin-user-count">{filteredUsers.length} users</span>
            <button className="admin-primary-button" disabled title="User creation is not connected in this preview" type="button">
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
                {filteredUsers.map(user => (
                  <tr key={user.id}>
                    <td className="admin-mono">{user.id}</td>
                    <td className="admin-strong admin-nowrap">{user.name}</td>
                    <td><Badge label={user.role} tone={user.role === 'Teacher' ? 'green' : 'blue'} /></td>
                    <td className="admin-muted admin-nowrap">{user.email}</td>
                    <td>{user.plan === '—' ? <span className="admin-empty-value">—</span> : <Badge label={user.plan} tone="purple" />}</td>
                    <td><Badge label={user.status} tone={user.status === 'Active' ? 'green' : 'gray'} /></td>
                    <td className="admin-muted admin-nowrap">{user.joined}</td>
                    <td>
                      <button className="admin-text-button" disabled title="Editing is not connected in this preview" type="button">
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

      {activeTab === 'subscriptions' && (
        <div className="admin-section-stack" role="tabpanel" aria-labelledby="admin-tab-subscriptions">
          <section className="admin-panel">
            <div className="admin-panel-heading"><SectionTitle>All Student Subscriptions</SectionTitle></div>
            <div className="admin-table-scroll">
              <table className="admin-table">
                <thead>
                  <tr>
                    {['Student', 'Plan', 'Status', 'Billing Date', 'Amount', 'Actions'].map(heading => (
                      <th key={heading} scope="col">{heading}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {subscriptions.map(subscription => (
                    <tr key={subscription.name}>
                      <td className="admin-strong admin-nowrap">{subscription.name}</td>
                      <td><Badge label={subscription.plan} tone={subscription.plan === 'Pro' ? 'purple' : 'blue'} /></td>
                      <td><Badge label={subscription.status} tone={subscription.status === 'Active' ? 'green' : 'gray'} /></td>
                      <td className="admin-muted admin-nowrap">{subscription.date}</td>
                      <td className="admin-strong">{subscription.amount}</td>
                      <td className="admin-action-cell">
                        <button className="admin-text-button" disabled title="Subscription changes are not connected in this preview" type="button">Upgrade</button>
                        <button className="admin-text-button admin-text-button--danger" disabled title="Subscription changes are not connected in this preview" type="button">Cancel</button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          <section className="admin-panel admin-plan-panel">
            <SectionTitle>Plan Distribution</SectionTitle>
            {[
              { label: 'Pro Plan', count: 782, color: '#7c3aed' },
              { label: 'Basic Plan', count: 422, color: '#a78bfa' },
              { label: 'Free Trial', count: 193, color: '#ddd6fe' },
            ].map(plan => (
              <div className="admin-plan-row" key={plan.label}>
                <div className="admin-plan-label">
                  <span>{plan.label}</span>
                  <span className="admin-mono">{plan.count}</span>
                </div>
                <div className="admin-progress-track" role="progressbar" aria-label={plan.label} aria-valuemax={1397} aria-valuemin={0} aria-valuenow={plan.count}>
                  <div style={{ width: `${(plan.count / 1397) * 100}%`, backgroundColor: plan.color }} />
                </div>
              </div>
            ))}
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
