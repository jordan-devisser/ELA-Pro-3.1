import Subscriptions from './Subscription.tsx'
import './AccountDetails.css'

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
    <main className="login-page account-details-page">
      <section className="login-card">
        <h1>Account Details</h1>
        <div className="account-details-table-wrapper">
          <table className="account-details-table">
            <tbody>
              <tr>
                <th scope="row">Name</th>
                <td>{firstName} {lastName}</td>
              </tr>
              <tr>
                <th scope="row">Email</th>
                <td>{email}</td>
              </tr>
              <tr>
                <th scope="row">Role</th>
                <td>{role}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
      {role === 'student' ? <Subscriptions firstName={firstName} /> : null}
    </main>
  )
}

export default AccountDetails