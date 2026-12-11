import React, { Component, type ErrorInfo, type ReactNode } from "react";

interface Props {
  children: ReactNode;
  fallback?: ReactNode;
}

interface State {
  hasError: boolean;
  error: Error | null;
}

export class ErrorBoundary extends Component<Props, State> {
  constructor(props: Props) {
    super(props);
    this.state = { hasError: false, error: null };
  }

  static getDerivedStateFromError(error: Error): State {
    return { hasError: true, error };
  }

  override componentDidCatch(error: Error, errorInfo: ErrorInfo): void {
    console.error("[ErrorBoundary] Uncaught error:", error, errorInfo);
  }

  override render() {
    if (this.state.hasError && this.state.error) {
      return (
        this.props.fallback ?? (
          <div style={{
            minHeight: "100vh",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            background: "#0f1117",
            color: "#e8eaf2",
            fontFamily: "inherit",
            padding: 24,
          }}>
            <div style={{ maxWidth: 500, textAlign: "center" }}>
              <div style={{ fontSize: 48, marginBottom: 16 }}>⚠️</div>
              <h2 style={{ marginBottom: 8 }}>Что-то пошло не так</h2>
              <p style={{ color: "#9ca0b8", fontSize: 14, marginBottom: 20 }}>
                {this.state.error.message}
              </p>
              <pre style={{
                background: "#1e2235",
                padding: 12,
                borderRadius: 8,
                fontSize: 11,
                color: "#9ca0b8",
                textAlign: "left",
                overflow: "auto",
                maxHeight: 200,
              }}>
                {this.state.error.stack}
              </pre>
              <button
                onClick={() => { this.setState({ hasError: false, error: null }); window.location.reload(); }}
                style={{
                  marginTop: 16,
                  padding: "8px 20px",
                  background: "#8b7cf6",
                  color: "#fff",
                  border: "none",
                  borderRadius: 8,
                  cursor: "pointer",
                  fontFamily: "inherit",
                  fontSize: 13,
                }}
              >
                Перезагрузить
              </button>
            </div>
          </div>
        )
      );
    }
    return this.props.children;
  }
}
