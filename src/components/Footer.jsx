import { Link } from 'react-router-dom';
import { Github, Heart, Instagram, Youtube } from 'lucide-react';
import Logo from './Logo';

export default function Footer() {
  return (
    <footer className="footer">
      <div className="container footer__grid">
        <div className="footer__brand">
          <Logo />
          <p>
            A simpler way to save the videos you love. Fast, simple and beautifully straightforward.
          </p>
          <div className="footer__socials">
            <a href="https://instagram.com" target="_blank" rel="noreferrer" aria-label="Instagram">
              <Instagram size={17} />
            </a>
            <a href="https://youtube.com" target="_blank" rel="noreferrer" aria-label="YouTube">
              <Youtube size={17} />
            </a>
            <a href="https://github.com" target="_blank" rel="noreferrer" aria-label="GitHub">
              <Github size={17} />
            </a>
          </div>
        </div>

        <div className="footer__column">
          <h4>Product</h4>
          <Link to="/#features">Features</Link>
          <Link to="/#how-it-works">How it works</Link>
          <Link to="/#platforms">Supported platforms</Link>
          <Link to="/#downloader">Downloader</Link>
        </div>

        <div className="footer__column">
          <h4>Workspace</h4>
          <Link to="/history">Download history</Link>
          <Link to="/#features">Formats &amp; quality</Link>
          <Link to="/#faq">FAQ</Link>
        </div>

        <div className="footer__column footer__note">
          <h4>Good to know</h4>
          <p>Links you submit are processed by the Downly server to fetch video info and prepare downloads. Only download content you own or have permission to save.</p>
          <span className="footer__status"><i /> All systems operational</span>
        </div>
      </div>

      <div className="container footer__bottom">
        <span>© {new Date().getFullYear()} Downly. All rights reserved.</span>
        <span className="footer__made">
          Crafted with <Heart size={13} fill="currentColor" /> for creators
        </span>
      </div>
    </footer>
  );
}
