type AccountDetailsProps = {
  firstName: string
  lastName: string
  email: string
  role: string
}

function AccountDetails({
  firstName,
  lastName,
  email,
  role,
}: AccountDetailsProps) {
  return (
    <main className="login-page">
      <section className="login-card">
        <h1>Account Details</h1>
        <dl>
          <dt>Name</dt>
          <dd>
            {firstName} {lastName}
          </dd>
          <dt>Email</dt>
          <dd>{email}</dd>
          <dt>Role</dt>
          <dd>{role}</dd>
        </dl>
      </section>
    </main>
  )
}

export default AccountDetails