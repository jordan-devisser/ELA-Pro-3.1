import bookLogo from '../assets/book_icon.svg'

function TopBanner() {
  return (
    <header className="top-banner">
      <div className="banner-brand">
        <img
          src={bookLogo}
          alt="ELA Pro"
          className="banner-icon"
        />

        <span className="banner-title">ELA Pro</span>
      </div>
    </header>
  )
}

export default TopBanner