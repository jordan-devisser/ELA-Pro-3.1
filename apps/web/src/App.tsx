import { useEffect, useState } from 'react'
import ELAlogo from './assets/favicon.ico'

import './App.css'

import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom'
import { useMsal } from '@azure/msal-react'

import { loginRequest } from './auth/msalConfig'

// import each of the dashboards once setup properly
import StudentDashboard from './features/student/StudentDashboard'
import TeacherDashboard from './features/teacher/TeacherDashboard'
import AdminDashboard from './features/admin/AdminDashboard'
import TopBanner from './features/TopBanner'

type DashboardRole = 'student' | 'teacher' | 'admin'

type CurrentUserResponse = {
  id: number
  email: string
  first_name: string
  last_name: string
  role_id: number
  role: string
  is_active: boolean
}

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000'

const normalizeRole = (value?: string | string[] | null): DashboardRole | null => {
  const rawRole = Array.isArray(value) ? value[0] : value

  if (!rawRole) return null

  const role = rawRole.toLowerCase()

  if (role === 'student' || role === 'students') return 'student'
  if (role === 'teacher' || role === 'teachers') return 'teacher'
  if (role === 'admin' || role === 'administrator' || role === 'administrators') return 'admin'

  return null
}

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
        return {
          id: payload.id ?? 0,
          email: payload.email,
          first_name: payload.first_name ?? 'User',
          last_name: payload.last_name ?? 'User',
          role_id: payload.role_id ?? 0,
          role: normalizeRole(payload.role) ?? payload.role,
          is_active: payload.is_active ?? true,
        }
      }
    } catch {
      // Continue trying the next endpoint; the app falls back to the token claims if needed.
    }
  }

  return null
}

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

  const normalizedCurrentRole = normalizeRole(currentUser.role)

  if (!normalizedCurrentRole) {
    return <Navigate to="/" replace />
  }

  if (normalizedCurrentRole !== allowedRole) {
    return <Navigate to={`/${normalizedCurrentRole}`} replace />
  }

  return <>{children}</>
}

function App() {
  const { instance, accounts } = useMsal()
  const activeAccount = accounts[0]
  const [currentUser, setCurrentUser] = useState<CurrentUserResponse | null>(null)
  const [authError, setAuthError] = useState<string | null>(null)

  useEffect(() => {
    instance.handleRedirectPromise().catch((error) => {
      console.error('MSAL redirect error:', error)
    })
  }, [instance])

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

  const handleLogin = () => {
    if (!import.meta.env.VITE_ENTRA_CLIENT_ID) {
      window.alert(
        'Add VITE_ENTRA_CLIENT_ID and VITE_ENTRA_AUTHORITY to apps/web/.env before logging in with Microsoft.',
      )
      return
    }

    instance.loginRedirect(loginRequest)
  }

  return (
    <BrowserRouter>
      <Routes>
        <Route
          path="/"
          element={
            currentUser ? (
              <Navigate to={`/${normalizeRole(currentUser.role) ?? ''}`} replace />
            ) : (
              <main className="login-page">
                <section className="login-card">
                  <img src={ELAlogo} className="book" alt="ELA Pro logo" />

                  <h1>Welcome to ELA Pro</h1>

                  <p className="subtitle">
                    Your AI-powered IELTS assessment platform.
                  </p>

                  {authError ? (
                    <p className="login-info" style={{ color: '#b91c1c', maxWidth: '28rem' }}>
                      {authError}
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

        <Route
          path="/student"
          element={
            <ProtectedRoute allowedRole="student" currentUser={currentUser}>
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

        <Route
          path="/teacher"
          element={
            <ProtectedRoute allowedRole="teacher" currentUser={currentUser}>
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

        <Route
          path="/admin"
          element={
            <ProtectedRoute allowedRole="admin" currentUser={currentUser}>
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

        <Route
          path="*"
          element={<Navigate to={currentUser ? `/${normalizeRole(currentUser.role) ?? ''}` : '/'} replace />}
        />
      </Routes>
    </BrowserRouter>
  )
}

export default App
