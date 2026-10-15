
interface TeacherDashboardProps {
  firstName: string
  userID: number
}

function TeacherDashboard({
  firstName,
  userID,
}: TeacherDashboardProps) {
  return (
    <main>
      <h1>Teacher Dashboard</h1>

      <p>
        Logged in as {firstName} (ID: {userID})
      </p>
    </main>
  )
}

export default TeacherDashboard
