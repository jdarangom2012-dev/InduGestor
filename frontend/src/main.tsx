import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { AuthProvider } from "./auth/AuthProvider";
import { BackendStatusProvider } from "./system/BackendStatusProvider";
import { ThemeProvider } from "./theme/ThemeProvider";
import "./index.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ThemeProvider>
      <BackendStatusProvider>
        <AuthProvider>
          <App />
        </AuthProvider>
      </BackendStatusProvider>
    </ThemeProvider>
  </StrictMode>,
);
