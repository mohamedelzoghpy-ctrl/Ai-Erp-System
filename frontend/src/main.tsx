import { Suspense, StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App";
import { RootErrorBoundary } from "./ErrorBoundary";
import { Loading } from "./ui";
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

// حدود الجذر: أي تعليق lazy (مثل مسار return <Login/> عند الخروج) يظهر fallback،
// وأي عطل رسم يعرض رسالة استرجاع بدل إفراغ الجذر = الشاشة البيضاء (عطل 2026-11-29).
// ترتيب مقصود: ErrorBoundary أولاً ثم Suspense داخل المزودات (Loading يحتاج I18n).
createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <RootErrorBoundary>
      <BrowserRouter>
        <I18nProvider>
          <AuthProvider>
            <Suspense fallback={<Loading />}>
              <App />
            </Suspense>
          </AuthProvider>
        </I18nProvider>
      </BrowserRouter>
    </RootErrorBoundary>
  </StrictMode>,
);
