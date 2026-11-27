import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App";
import { AuthProvider } from "./auth";
import { I18nProvider } from "./i18n";
import { initErrorReporting } from "./errlog";
import "./styles.css";

// مُبلّغ الأخطاء: أي خطأ واجهة يذهب لسجل الأخطاء الدائم في الباك-إند
initErrorReporting();

// الوضع الداكن: يُطبَّق قبل الرسم لمنع وميض الألوان عند فتح البرنامج
const savedTheme = localStorage.getItem("theme");
if (savedTheme === "dark" || savedTheme === "light") {
  document.documentElement.dataset.theme = savedTheme;
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <I18nProvider>
        <AuthProvider>
          <App />
        </AuthProvider>
      </I18nProvider>
    </BrowserRouter>
  </StrictMode>,
);
