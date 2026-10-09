import './WelcomeBanner.css'

interface WelcomeBannerProps {
  firstName: string
  role: string
    userID: number
}

function WelcomeBanner({ 
    firstName,
    role,
    userID
}: WelcomeBannerProps) {
    const now = new Date()
    const currentDate = new Intl.DateTimeFormat(undefined, {
        weekday: 'long',
        month: 'long',
        day: 'numeric',
        year: 'numeric',
    }).format(now)
    const greeting = now.getHours() < 12 ? 'Good morning' : 'Good afternoon'

    return (
        <section className="welcome-banner" aria-label="Welcome">
        <div className="welcome-background" style={{ background: 'linear-gradient(135deg, #1D4ED8 0%, #2563EB 70%, #3B82F6 100%)' }}>
            <div className="background" style={{ background: 'white', transform: 'translate(30%,-40%)' }} />
            <p className="Date-msg">{currentDate}</p>
            <h1 className="Welcome-msg">{greeting}, {firstName} {userID}.</h1>
            {/* IF STUDENT, THEN DISPLAY STUDENT STATISTICS */}
            {role === 'student' && (
                <>
                    <p className="Date-msg">You've submitted 4 essays this month. Average band: 6.75</p>
                    <div className="score-summary">
                        {[['41', 'Total Submissions'], ['6.75', 'Avg Band Score'], ['7.5', 'Personal Best']].map(([v, l]) => (
                            <div key={l}><p className="Welcome-msg">{v}</p><p className="Date-msg">{l}</p></div>
                        ))}
                    </div>
                </>
            )}

            {/* IF TEACHER, THEN DISPLAY TEACHER STATISTICS */}
            {role === 'teacher' && (
                <p className="Date-msg">You have 3 pending reviews and 2 new messages.</p>
            )}

            {/* IF ADMIN, THEN DISPLAY ADMIN STATISTICS */}
            {role === 'admin' && (
                <p className="Date-msg">You have 5 new notifications and 1 pending approval.</p>
            )}

        </div>
        </section>
    )
}

export default WelcomeBanner
