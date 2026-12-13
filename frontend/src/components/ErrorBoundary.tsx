import { Component, type ErrorInfo, type ReactNode } from "react";
import { StateView } from "./StateView";

type Props = { children: ReactNode; resetKey?: unknown };
type State = { failed: boolean };

/** Evita la pantalla en blanco ante un error de interfaz; muestra el estado de error inesperado. */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { failed: false };

  static getDerivedStateFromError(): State {
    return { failed: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("Error de interfaz", error, info.componentStack);
  }

  componentDidUpdate(previous: Props) {
    if (this.state.failed && previous.resetKey !== this.props.resetKey) this.setState({ failed: false });
  }

  render() {
    if (this.state.failed) {
      return (
        <StateView
          state="error"
          description="La pantalla no se pudo mostrar. Recarga la página o vuelve al resumen."
          onRetry={() => window.location.reload()}
        />
      );
    }
    return this.props.children;
  }
}
