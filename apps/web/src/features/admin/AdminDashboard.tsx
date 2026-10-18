interface AdminDashboardProps {
  firstName: string
  userID: number
}

function AdminDashboard({
  firstName,
  userID,
}: AdminDashboardProps) {
  return (
    <main>
      <h1>Admin Dashboard</h1>

      <p>
        Logged in as {firstName} (ID: {userID})
      </p>
    </main>
  )
}

export default AdminDashboard
