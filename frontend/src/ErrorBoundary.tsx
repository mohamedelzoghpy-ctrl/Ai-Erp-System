/** حدود خطأ على مستوى الجذر: أي عطل رسم (مثل تعليق lazy أثناء تحديث متزامن عند
 *  تسجيل الخروج — React #426) يعرض رسالة استرجاع بدل إفراغ الجذر = شاشة بيضاء.
 *  الخطأ يُبلَّغ لسجل الأخطاء الدائم مباشرة (خارج فلتر "الضوضاء المتعافية" في
 *  errlog.ts — لأن الوصول إلى هنا يعني أنه لم يتعفَ فعلاً). */
import { Component, type ErrorInfo, type ReactNode } from "react";
import { api } from "./api";

interface Props {
  children: ReactNode;
}

interface State {
  error: Error | null;
}

export class RootErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, _info: ErrorInfo) {
    try {
      void api
        .post("/error-logs/client", {
          message: `[error-boundary] ${error.message}`.slice(0, 1000),
          stack: (error.stack ?? "").slice(0, 8000),
          url: window.location.pathname.slice(0, 300),
          source: "frontend",
        })
        .catch(() => {});
    } catch {
      // الإبلاغ اختياري — لا نسمح له بكسر حدود الخطأ نفسها
    }
  }

  render() {
    if (this.state.error) {
      return (
        <div className="card" style={{ maxWidth: 480, margin: "80px auto", textAlign: "center" }}>
          <h2>حدث خطأ غير متوقع</h2>
          <p style={{ color: "var(--muted, #666)" }}>
            تعذّر إكمال عرض الشاشة. بياناتك آمنة — أعد تحميل الصفحة للمتابعة، وإن تكرر الأمر فسجّل الدخول من جديد.
          </p>
          <button type="button" className="btn btn-primary" onClick={() => window.location.reload()}>
            إعادة تحميل الصفحة
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}
