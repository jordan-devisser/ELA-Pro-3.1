import { useState } from 'react'
import { useMsal } from '@azure/msal-react'
import bookLogo from '../assets/book_icon.svg'
import userIcon from '../assets/user_icon.svg'

import './TopBanner.css'

function TopBanner() {
  const { instance, accounts } = useMsal()
  const [isMenuOpen, setIsMenuOpen] = useState(false)

  const handleLogout = () => {
    instance.logoutRedirect({
      postLogoutRedirectUri: import.meta.env.VITE_ENTRA_REDIRECT_URI ?? window.location.origin,
    })
  }

  const activeAccount = accounts[0]
  const userLabel = activeAccount?.username ?? 'User'

  return (
    <header className="top-banner">
      {/* Top left logo */}
      <div className="banner-brand">
        <img
          src={bookLogo}
          alt="ELA Pro"
          className="banner-icon"
        />
        <span className="banner-title">ELA Pro</span>
      </div>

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
            <div className="user-menu-header">{userLabel}</div>       {/* Possibly update this so that it allows user to view their settings? rather than just listing email*/}
            <button
              type="button"
              className="logout-button"
              onClick={handleLogout}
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