
interface TeacherDashboardProps {
  firstName: string
  lastName: string
  role: string
}

function TeacherDashboard({
  firstName,
  lastName,
  role,
}: TeacherDashboardProps) {
  return (
    <main>
      <h1>Teacher Dashboard</h1>

      <p>
        Logged in as {firstName} {lastName} - {role}
      </p>
    </main>
  )
}

export default TeacherDashboard
