import { useState } from 'react'
import { useMsal } from '@azure/msal-react'
import { useLocation, useNavigate } from 'react-router-dom'
import bookLogo from '../assets/book_icon.svg'
import userIcon from '../assets/user_icon.svg'

import './TopBanner.css'

function TopBanner({ homePath }: { homePath: string }) {
  const { instance } = useMsal()
  const [isMenuOpen, setIsMenuOpen] = useState(false)
  const location = useLocation()
  const navigate = useNavigate()

  const handleLogout = () => {
    instance.logoutRedirect({
      postLogoutRedirectUri: import.meta.env.VITE_ENTRA_REDIRECT_URI ?? window.location.origin,
    })
  }

  // MAKE SURE TO UPDATE THIS PRIOR TO MERGE WITH MAIN (RATHER THAN PREVIEW SHOULD PASS ACTUAL ACCOUNT DETAILS)
  const accountDetails = () => {
    const isPreviewRoute =
      import.meta.env.DEV && location.pathname.startsWith('/__preview/')
    setIsMenuOpen(false)
    navigate(isPreviewRoute ? '/__preview/account' : '/account')
  }

  const handleMenuLogout = () => {
    setIsMenuOpen(false)
    handleLogout()
  }

  return (
    <header className="top-banner">
      {/* Top left logo, clicking on it returns the user to their home page */}
      <button
        type="button"
        className="banner-brand"
        aria-label="Go to home page"
        onClick={() => navigate(homePath)}
      >
        <img
          src={bookLogo}
          alt=""
          className="banner-icon"
        />
        <span className="banner-title">ELA Pro</span>
      </button>

      {/* Top right user menu */}
      <div className="top-banner-user">
        <button
          type="button"
          className="user-menu-button"
          aria-label="Open user menu"
          aria-expanded={isMenuOpen}
          onClick={() => setIsMenuOpen((current) => !current)}
        >
          <img src={userIcon} alt="User account" className="user-icon" />
        </button>

        {isMenuOpen ? (
          <div className="user-menu" role="menu">
            <button
              type="button"
              className="logout-button"
              onClick={accountDetails}
            >
              Account Details
            </button>
            <button
              type="button"
              className="logout-button"
              onClick={handleMenuLogout}
            >
              Logout
            </button>
          </div>
        ) : null}
      </div>
    </header>
  )
}

export default TopBanner