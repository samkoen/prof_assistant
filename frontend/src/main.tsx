import React from "react";
import ReactDOM from "react-dom/client";
import { CacheProvider } from "@emotion/react";
import { ThemeProvider, CssBaseline } from "@mui/material";
import { BrowserRouter } from "react-router-dom";
import "katex/dist/katex.min.css";
import App from "./App";
import { theme } from "./theme";
import { AuthProvider } from "./context/AuthContext";
import { emotionCache } from "./emotion/caches";
import { setupBidiShortcuts } from "./utils/setupBidiShortcuts";

setupBidiShortcuts();

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <CacheProvider value={emotionCache}>
      <ThemeProvider theme={theme}>
        <CssBaseline />
        <BrowserRouter>
          <AuthProvider>
            <App />
          </AuthProvider>
        </BrowserRouter>
      </ThemeProvider>
    </CacheProvider>
  </React.StrictMode>
);
