import { useEffect, useState } from 'react'
import ELAlogo from './assets/favicon.ico'

import './App.css'

import { BrowserRouter, Routes, Route, Navigate, useLocation } from 'react-router-dom'
import { useMsal } from '@azure/msal-react'

import { loginRequest } from './auth/msalConfig'

// import each of the dashboards once setup properly
import StudentDashboard from './features/student/StudentDashboard'
import TeacherDashboard from './features/teacher/TeacherDashboard'
import AdminDashboard from './features/admin/AdminDashboard'
import TopBanner from './features/TopBanner'

// Supported dashboard roles in the application.
type DashboardRole = 'Student' | 'Teacher' | 'Administrator'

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

// The backend will only ever return one of the three allowed role names.
const isValidRole = (role: string): role is DashboardRole =>
  role === 'Student' || role === 'Teacher' || role === 'Administrator'

// Fetch the authenticated user from the API using the token returned by MSAL.
// The backend is the source of truth for current user details and role assignment.
async function fetchCurrentUserFromApi(
  accessToken: string,
): Promise<CurrentUserResponse | null> {
  const endpoints = [
    `${API_BASE_URL}/api/me`,
    `${API_BASE_URL}/api/users/me`,
    `${API_BASE_URL}/me`,
  ]

  for (const endpoint of endpoints) {
    try {
      const response = await fetch(endpoint, {
        headers: {
          Authorization: `Bearer ${accessToken}`,
          Accept: 'application/json',
        },
      })

      if (!response.ok) continue

      const payload = (await response.json()) as Partial<CurrentUserResponse>

      if (payload?.role && typeof payload.email === 'string') {
        const role = payload.role

        if (!isValidRole(role)) {
          return null
        }

        return {
          id: payload.id ?? 0,
          email: payload.email,
          first_name: payload.first_name ?? 'User',
          last_name: payload.last_name ?? 'User',
          role_id: payload.role_id ?? 0,
          role,
          is_active: payload.is_active ?? true,
        }
      }
    } catch {
      // Continue trying the next endpoint; the app falls back to the token claims if needed.
    }
  }

  return null
}

// Guard component that blocks access to dashboard routes unless the logged in user has the correct role.
function ProtectedRoute({
  allowedRole,
  currentUser,
  children,
}: {
  allowedRole: DashboardRole
  currentUser: CurrentUserResponse | null
  children: React.ReactNode
}) {
  if (!currentUser || !currentUser.is_active) {
    return <Navigate to="/" replace />
  }

  if (!isValidRole(currentUser.role)) {
    return <Navigate to="/" replace />
  }

  if (currentUser.role !== allowedRole) {
    return <Navigate to={`/${currentUser.role}`} replace />
  }

  return <>{children}</>
}

function App() {
  // MSAL provides the active account after Entra sign-in and redirect handling.
  const { instance, accounts } = useMsal()
  const activeAccount = accounts[0]
  const location = useLocation()
  const [currentUser, setCurrentUser] = useState<CurrentUserResponse | null>(null)
  const [authError, setAuthError] = useState<string | null>(null)
  const loginPageError =
    (location.state as { error?: string } | null)?.error ?? authError ?? null

  // Handle the redirect callback when the user returns from Microsoft Entra ID.
  useEffect(() => {
    instance.handleRedirectPromise().catch((error) => {
      console.error('MSAL redirect error:', error)
    })
  }, [instance])

  // Fetch the current user from the API once the account is available.
  useEffect(() => {
    const loadCurrentUser = async () => {
      if (!activeAccount) {
        setCurrentUser(null)
        setAuthError(null)
        return
      }

      const accessToken = activeAccount.idToken ?? ''

      if (!accessToken) {
        setAuthError('Unable to retrieve the authenticated user because the access token is missing.')
        setCurrentUser(null)
        return
      }

      const apiUser = await fetchCurrentUserFromApi(accessToken)

      if (!apiUser) {
        setAuthError(
          'Unable to load the current user and role from the API. Please check the backend /me endpoint and user data configuration.',
        )
        setCurrentUser(null)
        return
      }

      setCurrentUser(apiUser)
      setAuthError(null)
    }

    void loadCurrentUser()
  }, [activeAccount, instance])

  // Start the Microsoft Entra sign-in flow using the configured app registration.
  const handleLogin = () => {
    if (!import.meta.env.VITE_ENTRA_CLIENT_ID) {
      window.alert(
        'Add VITE_ENTRA_CLIENT_ID and VITE_ENTRA_AUTHORITY to apps/web/.env before logging in with Microsoft.',
      )
      return
    }

    instance.loginRedirect(loginRequest)
  }

  // Routes define which pages are public and which are role-protected dashboards.
  return (
    <BrowserRouter>
      <Routes>
        {/* Public login page. Anyone can open it before authentication. */}
        <Route
          path="/"
          element={
            currentUser ? (
              <Navigate to={`/${currentUser.role}`} replace />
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
                    Login with Microsoft
                  </button>

                  <p className="login-info">
                    Sign in using your ELA Pro account
                  </p>
                </section>
              </main>
            )
          }
        />

        {/* Student-only dashboard. */}
        <Route
          path="/student"
          element={
            <ProtectedRoute allowedRole="Student" currentUser={currentUser}>
              <>
                <TopBanner />
                <StudentDashboard
                  firstName={currentUser?.first_name ?? 'John'}
                  lastName={currentUser?.last_name ?? 'Doe'}
                  role="Student"
                />
              </>
            </ProtectedRoute>
          }
        />

        {/* Teacher-only dashboard. */}
        <Route
          path="/teacher"
          element={
            <ProtectedRoute allowedRole="Teacher" currentUser={currentUser}>
              <>
                <TopBanner />
                <TeacherDashboard
                  firstName={currentUser?.first_name ?? 'Jane'}
                  lastName={currentUser?.last_name ?? 'Smith'}
                  role="Teacher"
                />
              </>
            </ProtectedRoute>
          }
        />

        {/* Admin-only dashboard. */}
        <Route
          path="/admin"
          element={
            <ProtectedRoute allowedRole="Administrator" currentUser={currentUser}>
              <>
                <TopBanner />
                <AdminDashboard
                  firstName={currentUser?.first_name ?? 'Someone'}
                  lastName={currentUser?.last_name ?? 'Else'}
                  role="Administrator"
                />
              </>
            </ProtectedRoute>
          }
        />

        {/* Catch-all route: if the user role is unrecognised, do not redirect to a dashboard. Stay on the login page and show an error. */}
        <Route
          path="*"
          element={
            currentUser && isValidRole(currentUser.role) ? (
              <Navigate to={`/${currentUser.role}`} replace />
            ) : (
              <Navigate
                to="/"
                replace
                state={{ error: 'Unknown user role. Please contact your administrator.' }}
              />
            )
          }
        />
      </Routes>
    </BrowserRouter>
  )
}

export default App
