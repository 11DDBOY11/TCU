import { Component, ReactNode } from 'react';

interface Props {
  children: ReactNode;
}

interface State {
  hasError: boolean;
  message: string;
}

/** Catch unexpected rendering errors and present an accessible recovery UI. */
export class ErrorBoundary extends Component<Props, State> {
  public override state: State = { hasError: false, message: '' };

  public static getDerivedStateFromError(error: Error): State {
    return { hasError: true, message: error.message };
  }

  public override componentDidCatch(): void {
    // Handled via fallback UI; avoid noisy console dumps in production.
  }

  public override render(): ReactNode {
    if (this.state.hasError) {
      return (
        <div role="alert" className="card" style={{ margin: '2rem auto', maxWidth: 640 }}>
          <h2>Something went wrong</h2>
          <p>{this.state.message || 'An unexpected UI error occurred.'}</p>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => this.setState({ hasError: false, message: '' })}
          >
            Reload View
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}
