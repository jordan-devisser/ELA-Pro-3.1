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
  return (
    <main>
      <h1>Student Dashboard</h1>

      <p>
        Logged in as {firstName} {lastName} - {role}
      </p>
    </main>
  )
}

export default StudentDashboard
