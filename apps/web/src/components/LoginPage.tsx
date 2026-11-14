import ELAlogo from '../assets/favicon.ico'

interface LoginPageProps {
  error: string | null
  onLogin: () => void
}

export function LoginPage({ error, onLogin }: LoginPageProps) {
  return (
    <main className="login-page">
      <section className="login-card">
        <img src={ELAlogo} className="book" alt="ELA Pro logo" />

        <h1>Welcome to ELA Pro</h1>

        <p className="subtitle">
          Your AI-powered IELTS assessment platform.
        </p>

        {error ? (
          <p className="login-info" style={{ color: '#b91c1c', maxWidth: '28rem' }}>
            {error}
          </p>
        ) : null}

        <button
          type="button"
          className="LoginButton"
          onClick={onLogin}
        >
          Login / Signup with Microsoft
        </button>

        <p className="login-info">
          Sign in using your ELA Pro account
        </p>
      </section>
    </main>
  )
}

export function LoginLoadingScreen() {
  return (
    <main className="login-page" role="status" aria-live="polite">
      <section className="login-card login-loading-card">
        <span className="login-loading-spinner" aria-hidden="true" />
        <h1>Signing you in</h1>
        <p className="subtitle">Please wait while we finish signing in to your account.</p>
      </section>
    </main>
  )
}
