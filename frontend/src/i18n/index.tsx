import { createContext, useContext, useState, useEffect, type ReactNode } from "react";
import { setFormatLang } from "../format";
import { translations, type Lang } from "./dictionaries";

export type { Lang };

const STORAGE_KEY = "erp_lang";

interface Ctx { lang: Lang; setLang: (l: Lang) => void; t: (key: string) => string; dir: "rtl" | "ltr"; }
const I18nContext = createContext<Ctx | null>(null);

export function I18nProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<Lang>(() => {
    const stored = localStorage.getItem(STORAGE_KEY) as Lang | null;
    if (stored === "en" || stored === "ar") return stored;
    return "ar";
  });
  const setLang = (l: Lang) => { localStorage.setItem(STORAGE_KEY, l); setLangState(l); };
  const t = (key: string) => translations[lang][key] ?? translations["ar"][key] ?? key;
  const dir = lang === "ar" ? "rtl" : "ltr";
  useEffect(() => {
    document.documentElement.lang = lang;
    document.documentElement.dir = dir;
    setFormatLang(lang); // توحيد لغة تنسيق الأرقام والعملة والتواريخ مع لغة الواجهة
  }, [lang, dir]);
  return <I18nContext.Provider value={{ lang, setLang, t, dir }}>{children}</I18nContext.Provider>;
}

export function useI18n() {
  const c = useContext(I18nContext);
  if (!c) throw new Error("useI18n must be used inside I18nProvider");
  return c;
}

/** تسمية ثنائية اللغة للتسميات الثابتة خارج القاموس (خرائط الأنواع والحالات). */
export type Bi = { ar: string; en: string };

export function useT() {
  return useI18n().t;
}

export function fullLangName(l: Lang) {
  return l === "ar" ? "العربية" : "English";
}
