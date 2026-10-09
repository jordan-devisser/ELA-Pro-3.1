import './ExamScreen.css'

interface ExamScreenProps {
  onReturnToDashboard: () => void
}

function ExamScreen({ onReturnToDashboard }: ExamScreenProps) {
  return (
    <main className="student-dashboard exam-screen">
      <section className="subscription-card">
        <h1>Exam Screen</h1>
        <p>The exam experience is not available yet.</p>
        <button
          type="button"
          className="exam-return-button"
          onClick={onReturnToDashboard}
        >
          Return to dashboard
        </button>
      </section>
    </main>
  )
}

export default ExamScreen
