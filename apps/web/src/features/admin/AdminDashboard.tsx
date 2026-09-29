interface AdminDashboardProps {
  firstName: string
  lastName: string
  role: string
}

function AdminDashboard({
  firstName,
  lastName,
  role,
}: AdminDashboardProps) {
  return (
    <main>
      <h1>Admin Dashboard</h1>

      <p>
        Logged in as {firstName} {lastName} - {role}
      </p>
    </main>
  )
}

export default AdminDashboard
