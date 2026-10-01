//import { useState } from 'react'
import ELAlogo from './assets/favicon.ico'

import './App.css'

import { BrowserRouter, Routes, Route } from 'react-router-dom'
import { useMsal } from '@azure/msal-react'

// import each of the dashboards once setup properly
import StudentDashboard from './features/student/StudentDashboard'
import TeacherDashboard from './features/teacher/TeacherDashboard'
import AdminDashboard from './features/admin/AdminDashboard'
import TopBanner from './features/TopBanner'


// CURRENTLY HAVE FIRST NAME, LAST NAME, AND ROLE HARDCODED INTO EACH DASHBOARD COMPONENT. 
// EVENTUALLY UPDATE THIS SO THAT THE DASHBOARD COMPONENTS RECEIVE THIS DATA FROM THE LOGIN PAGE OR FROM A GLOBAL STATE MANAGEMENT SOLUTION LIKE REACT CONTEXT OR REDUX

function App() {
  const { instance } = useMsal();

  const handleLogin = () => {
    instance.loginRedirect()
  }
  return (
    <BrowserRouter>
      <Routes>

        {/* Login page */}
        <Route
          path="/"
          element={
            <main className="login-page">
              <section className="login-card">
                <img
                  src={ELAlogo}
                  className="book"
                  alt="ELA Pro logo"
                />

                <h1>Welcome to ELA Pro</h1>

                <p className="subtitle">
                  Your AI-powered IELTS assessment platform.
                </p>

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
          }
        />

{/* EVENTUALLY REPLACE THESE WITH THINGS LIKE firstName={user.firstName} etc.*/}
        {/* Student dashboard */}
        <Route
          path="/student"
          element={
            <>
              <TopBanner />
              <StudentDashboard 
                firstName="John"
                lastName="Doe"
                role="Student"
              />
            </>
          }
        />

        {/* Teacher dashboard */}
        <Route
          path="/teacher"
          element={
            <>
              <TopBanner />
              <TeacherDashboard 
                firstName="Jane"
                lastName="Smith"
                role="Teacher"
              />
            </>
          }
        />

        {/* Admin dashboard */}
        <Route
          path="/admin"
          element={
            <>
              <TopBanner />
              <AdminDashboard 
                firstName="Someone"
                lastName="Else"
                role="Administrator"
              />
            </>
          }
        />

      </Routes>
    </BrowserRouter>
  )
}


export default App
