import { Component } from 'react';
import { AlertCircle, RotateCcw } from 'lucide-react';

export default class ErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, message: '' };
  }

  static getDerivedStateFromError(error) {
    return {
      hasError: true,
      message: error?.message || 'An unexpected interface error occurred.',
    };
  }

  componentDidCatch(error) {
    if (import.meta.env.DEV) {
      // Keep console details limited to development only.
      // eslint-disable-next-line no-console
      console.error('Downly UI error boundary caught:', error);
    }
  }

  handleReload = () => {
    this.setState({ hasError: false, message: '' });
    if (typeof this.props.onReset === 'function') {
      this.props.onReset();
    } else if (typeof window !== 'undefined') {
      window.location.reload();
    }
  };

  render() {
    if (this.state.hasError) {
      return (
        <main className="container error-boundary" role="alert">
          <div className="error-card">
            <span className="error-card__icon"><AlertCircle size={22} /></span>
            <div>
              <h2>Something went wrong while displaying this page</h2>
              <p>{this.state.message}</p>
              <span>Your download history is safe in your browser. Try reloading the page.</span>
            </div>
            <button type="button" className="button button--primary button--sm" onClick={this.handleReload}>
              <RotateCcw size={15} /> Reload page
            </button>
          </div>
        </main>
      );
    }
    return this.props.children;
  }
}
