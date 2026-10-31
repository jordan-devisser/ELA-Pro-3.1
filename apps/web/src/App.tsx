import { useEffect, useState } from 'react'
import ELAlogo from './assets/favicon.ico'

import './App.css'

import { BrowserRouter, Routes, Route, Navigate, useLocation, useNavigate } from 'react-router-dom'
import { useMsal } from '@azure/msal-react'
import { InteractionRequiredAuthError, InteractionStatus } from '@azure/msal-browser'

import { tokenRequest } from './auth/msalConfig'

// import each of the dashboards once setup properly
import StudentDashboard from './features/student/StudentDashboard'
import ExamScreen from './features/student/ExamScreen'
import TeacherDashboard from './features/teacher/TeacherDashboard'
import AdminDashboard from './features/admin/AdminDashboard'
import AccountDetails from './components/AccountDetails'
import TopBanner from './components/TopBanner'

// Supported dashboard roles in the application.
type DashboardRole = 'student' | 'teacher' | 'admin'

// Matches the backend CurrentUserResponse contract used by the API.
type CurrentUserResponse = {
  id: number
  email: string
  first_name: string
  last_name: string
  role_id: number
  role: string
  is_active: boolean
}

// Base URL for the backend API used to fetch the authenticated user record.
const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000'

// Roles with dashboards are routed directly; other values reach the catch-all route.
const isValidRole = (role: string): role is DashboardRole =>
  role === 'student' || role === 'teacher' || role === 'admin'

const getRolePath = (role: string) =>
  isValidRole(role) ? `/${role}` : '/unknown-role'

// Fetch the authenticated user from the API using the token returned by MSAL.
// The backend is the source of truth for current user details and role assignment.
async function fetchCurrentUserFromApi(
  accessToken: string,
): Promise<CurrentUserResponse | null> {
  try {
    const response = await fetch(`${API_BASE_URL}/api/v1/me`, {
      headers: {
        Authorization: `Bearer ${accessToken}`,
        Accept: 'application/json',
      },
    })

    if (!response.ok) return null

    const payload = (await response.json()) as Partial<CurrentUserResponse>

    if (typeof payload?.role !== 'string' || typeof payload.email !== 'string') {
      return null
    }

    return {
      id: payload.id ?? 0,
      email: payload.email,
      first_name: payload.first_name ?? 'User',
      last_name: payload.last_name ?? 'User',
      role_id: payload.role_id ?? 0,
      role: payload.role,
      is_active: payload.is_active ?? true,
    }
  } catch {
    return null
  }
}

// Guard component that blocks access to dashboard routes unless the logged in user has the correct role.
function ProtectedRoute({
  allowedRole,
  currentUser,
  isLoadingUser,
  children,
}: {
  allowedRole?: DashboardRole
  currentUser: CurrentUserResponse | null
  isLoadingUser: boolean
  children: React.ReactNode
}) {
  if (isLoadingUser) {
    return (
      <main className="login-page" role="status">
        Loading your account...
      </main>
    )
  }

  if (!currentUser || !currentUser.is_active) {
    return <Navigate to="/" replace />
  }

  if (!isValidRole(currentUser.role)) {
    return <Navigate to="/" replace />
  }

  if (allowedRole && currentUser.role !== allowedRole) {
    return <Navigate to={`/${currentUser.role}`} replace />
  }

  return <>{children}</>
}

function AppRoutes() {
  // MSAL provides the active account after Entra sign-in and redirect handling.
  const { instance, accounts, inProgress } = useMsal()
  const activeAccount = accounts[0]
  const location = useLocation()
  const navigate = useNavigate()
  const [currentUser, setCurrentUser] = useState<CurrentUserResponse | null>(null)
  const [authError, setAuthError] = useState<string | null>(null)
  const [isLoadingUser, setIsLoadingUser] = useState(true)
  const loginPageError =
    (location.state as { error?: string } | null)?.error ?? authError ?? null

  // Fetch the current user from the API once the account is available.
  useEffect(() => {
    if (inProgress !== InteractionStatus.None) return

    const loadCurrentUser = async () => {
      if (!activeAccount) {
        setCurrentUser(null)
        setAuthError(null)
        setIsLoadingUser(false)
        return
      }

      setIsLoadingUser(true)
      let redirectStarted = false

      try {
        const response = await instance.acquireTokenSilent({
          ...tokenRequest,
          account: activeAccount,
        })
        const apiUser = await fetchCurrentUserFromApi(response.accessToken)

        if (!apiUser) {
          setAuthError(
            'Unable to load the current user and role from the API.',
          )
          setCurrentUser(null)
          return
        }

        setCurrentUser(apiUser)
        setAuthError(null)
      } catch (error) {
        if (error instanceof InteractionRequiredAuthError) {
          redirectStarted = true
          void instance
            .acquireTokenRedirect({ ...tokenRequest, account: activeAccount })
            .catch(() => {
              setAuthError('Unable to get an access token for the API. Please sign in again.')
              setIsLoadingUser(false)
            })
          return
        }

        setAuthError('Unable to get an access token for the API.')
        setCurrentUser(null)
      } finally {
        if (!redirectStarted) setIsLoadingUser(false)
      }
    }

    void loadCurrentUser()
  }, [activeAccount, inProgress, instance])

  // Start the Microsoft Entra sign-in flow using the configured app registration.
  const handleLogin = () => {
    if (!import.meta.env.VITE_ENTRA_CLIENT_ID) {
      window.alert(
        'Add VITE_ENTRA_CLIENT_ID and VITE_ENTRA_AUTHORITY to apps/web/.env before logging in with Microsoft.',
      )
      return
    }

    instance.loginRedirect(tokenRequest)
  }

  // Routes define which pages are public and which are role-protected dashboards.
  return (
    <Routes>
      {/* Page specific to development, remove for production */}
      {import.meta.env.DEV ? (
        <>
          <Route
            path="/__preview/student"
            element={
              <>
                <TopBanner homePath="/__preview/student" />
                <StudentDashboard
                  firstName={currentUser?.first_name ?? 'Student_Test'}
                  userID={currentUser?.id ?? 1}
                />
              </>
            }
          />
          <Route
            path="/__preview/student/exam"
            element={
              <>
                <TopBanner homePath="/__preview/student" />
                <ExamScreen
                  userID={currentUser?.id ?? 1}
                  preview
                  onReturnToDashboard={() => navigate('/__preview/student')}
                />
              </>
            }
          />
          <Route
            path="/__preview/teacher"
            element={
              <>
                <TopBanner homePath="/__preview/teacher" />
                <TeacherDashboard
                  firstName={currentUser?.first_name ?? 'Dr. Chen'}
                  userID={currentUser?.id ?? 2}
                />
              </>
            }
          />
          <Route
            path="/__preview/admin"
            element={
              <>
                <TopBanner homePath="/__preview/admin" />
                <AdminDashboard
                  firstName={currentUser?.first_name ?? 'Admin_Test'}
                  userID={currentUser?.id ?? 1}
                />
              </>
            }
          />
          <Route
            path="/__preview/account"
            element={
              <>
                <TopBanner homePath="/__preview/student" />
                <AccountDetails
                  firstName="Student"
                  lastName="Preview"
                  email="student@example.com"
                  role="student"
                />
              </>
            }
          />
        </>
      ) : null}

      {/* Public login page. Anyone can open it before authentication. */}
      <Route
        path="/"
        element={
          currentUser ? (
            <Navigate to={getRolePath(currentUser.role)} replace />
          ) : (
            <main className="login-page">
              <section className="login-card">
                <img src={ELAlogo} className="book" alt="ELA Pro logo" />

                <h1>Welcome to ELA Pro</h1>

                <p className="subtitle">
                  Your AI-powered IELTS assessment platform.
                </p>

                {loginPageError ? (
                  <p className="login-info" style={{ color: '#b91c1c', maxWidth: '28rem' }}>
                    {loginPageError}
                  </p>
                ) : null}

                <button
                  type="button"
                  className="LoginButton"
                  onClick={handleLogin}
                >
                  Login / Signup with Microsoft
                </button>

                <p className="login-info">
                  Sign in using your ELA Pro account
                </p>
              </section>
            </main>
          )
        }
      />

      {/* MSAL returns here as expected by RedirectURI; keep the route mounted until the user's role is loaded. */}
      <Route
        path="/auth/callback"
        element={
          isLoadingUser ? (
            <main className="login-page" role="status">
              Completing sign-in and account creation...
            </main>
          ) : currentUser ? (
            <Navigate to={getRolePath(currentUser.role)} replace />
          ) : (
            <Navigate
              to="/"
              replace
              state={authError ? { error: authError } : undefined}
            />
          )
        }
      />

      {/* Any recognized, signed-in role can view their account details. */}
      <Route
        path="/account"
        element={
          <ProtectedRoute
            currentUser={currentUser}
            isLoadingUser={isLoadingUser}
          >
            <>
              <TopBanner homePath={getRolePath(currentUser?.role ?? '')} />
              <AccountDetails
                firstName={currentUser?.first_name ?? 'User'}
                lastName={currentUser?.last_name ?? ''}
                email={currentUser?.email ?? ''}
                role={currentUser?.role ?? ''}
              />
            </>
          </ProtectedRoute>
        }
      />

      {/* Student-only dashboard. */}
      <Route
        path="/student"
        element={
          <ProtectedRoute
            allowedRole="student"
            currentUser={currentUser}
            isLoadingUser={isLoadingUser}
          >
            <>
              <TopBanner homePath="/student" />
              <StudentDashboard
                firstName={currentUser?.first_name ?? 'John'}
                userID={currentUser?.id ?? 0}
              />
            </>
          </ProtectedRoute>
        }
      />
      <Route
        path="/student/exam"
        element={
          <ProtectedRoute 
            allowedRole="student" 
            currentUser={currentUser} 
            isLoadingUser={isLoadingUser}>
            <>
              <TopBanner homePath="/student" />
              <ExamScreen
                userID={currentUser?.id ?? 0}
                onReturnToDashboard={() => navigate('/student')}
              />
            </>
          </ProtectedRoute>
        }
      />

      {/* Teacher-only dashboard. */}
      <Route
        path="/teacher"
        element={
          <ProtectedRoute
            allowedRole="teacher"
            currentUser={currentUser}
            isLoadingUser={isLoadingUser}
          >
            <>
              <TopBanner homePath="/teacher" />
              <TeacherDashboard
                firstName={currentUser?.first_name ?? 'Jane'}
                userID={currentUser?.id ?? 0}
              />
            </>
          </ProtectedRoute>
        }
      />

      {/* Admin-only dashboard. */}
      <Route
        path="/admin"
        element={
          <ProtectedRoute
            allowedRole="admin"
            currentUser={currentUser}
            isLoadingUser={isLoadingUser}
          >
            <>
              <TopBanner homePath="/admin" />
              <AdminDashboard
                firstName={currentUser?.first_name ?? 'Someone'}
                userID={currentUser?.id ?? 0}
              />
            </>
          </ProtectedRoute>
        }
      />

      {/* Catch-all route: unknown roles are shown here rather than sent to a dashboard. */}
      <Route
        path="*"
        element={
          isLoadingUser ? (
            <main className="login-page" role="status">
              Loading your account...
            </main>
          ) : currentUser && isValidRole(currentUser.role) ? (
            <Navigate to={`/${currentUser.role}`} replace />
          ) : currentUser ? (
            <main className="login-page">
              <section className="login-card">
                <h1>Unrecognized user role</h1>
                <p>
                  Unknown user role &quot;{currentUser.role}&quot;. Please
                  contact your administrator.
                </p>
              </section>
            </main>
          ) : (
            <Navigate
              to="/"
              replace
              state={{
                error: 'Unable to determine your user role. Please sign in again.',
              }}
            />
          )
        }
      />
    </Routes>
  )
}

function App() {
  return (
    <BrowserRouter>
      <AppRoutes />
    </BrowserRouter>
  )
}

export default App
