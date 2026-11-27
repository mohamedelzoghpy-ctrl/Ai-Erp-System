import { EN_FOR_ARABIC_KEYS } from "../i18n.arkeys.en";
import { DICT_AR } from "./dict.ar";
import { DICT_EN } from "./dict.en";

export type Lang = "ar" | "en";

export const translations: Record<Lang, Record<string, string>> = {
  ar: DICT_AR,
  en: DICT_EN,
};

// مفاتيح عربية تمررها الصفحات مباشرة إلى t() — تُدمج في القاموس الإنجليزي (عربي ← إنجليزي).
Object.assign(translations.en, EN_FOR_ARABIC_KEYS);
