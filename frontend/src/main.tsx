import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { AppProvider } from "./AppContext";
import DesktopGate from "./components/DesktopGate";
import App from "./App";
import "./app.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <DesktopGate>
        <AppProvider>
          <App />
        </AppProvider>
      </DesktopGate>
    </BrowserRouter>
  </StrictMode>,
);
