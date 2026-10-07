import { useState } from 'react'

interface StudentDashboardProps {
  firstName: string
  lastName: string
  role: string
}

function StudentDashboard({
  firstName,
  lastName,
  role,
}: StudentDashboardProps) {
  const accent = '#2563EB'
  const [activeTab, setActiveTab] = useState<'history' | 'subscription'>('history')
  const [expandedRow, setExpandedRow] = useState<string | null>(null)
  
  // FIX THIS PROPERLY ONCE EXAM.TSX IS SETUP FOR REDIRECT
  const onStartExam = () => {
    window.alert('Starting a new exam is not available yet.')
  }

  return (
    <main>
      <h1>Student Dashboard</h1>

      {/* Welcome banner */}
      {/* MAKE SURE ALL THE HARDCODED VALUES ARE REPLACED WITH ACCURATE VALUES FROM DATABASE */}
      <div className="welcome-background" style={{ background: 'linear-gradient(135deg, #1D4ED8 0%, #2563EB 70%, #3B82F6 100%)' }}>
        <div className="background" style={{ background: 'white', transform: 'translate(30%,-40%)' }} />
        <p className="Date-msg">Tuesday, July 22, 2026</p>
        <h1 className="Welcome-msg">Good morning, {firstName}.</h1>
        <p className="Date-msg">You've submitted 4 essays this month. Average band: 6.75</p>
        <div className="score-summary">
          {[['41', 'Total Submissions'], ['6.75', 'Avg Band Score'], ['7.5', 'Personal Best']].map(([v, l]) => (
            <div key={l}><p className="Welcome-msg">{v}</p><p className="Date-msg">{l}</p></div>
          ))}
        </div>
      </div>

      {/* Tabs + Start Exam button */}
      <div className="dashboard-tabs">
        <div className="dashboard-tab-buttons">
          {([['history', 'Past Submissions'], ['subscription', 'Subscription']] as const).map(([id, label]) => (
            <button key={id} onClick={() => setActiveTab(id)} className="selected-tab" style={activeTab === id ? { background: accent, color: 'white' } : { color: '#6B7280' }}>
              {label}
            </button>
          ))}
        </div>
        <button
          onClick={onStartExam}
          className="start-exam-button"
          style={{ background: accent }}
        >
          <span>✏️</span> Start New Exam
        </button>
      </div>



      {/* OLD CODE - DELETE LATER
      <p>
        Logged in as {firstName} {lastName} - {role}
      </p> 
      */}      
    </main>
  )
}

export default StudentDashboard
