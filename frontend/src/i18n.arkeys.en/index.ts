/** ترجمات إنجليزية للمفاتيح العربية — الصفحات تمرر النص العربي نفسه كمفتاح لـ t().
 *  تُدمج في قاموس en عند الإقلاع (i18n/).
 *  مقسّمة لمقاطع متماسة تُدمج بترتيبها الأصلي — يُحفظ بذلك ترتيب المفاتيح نفسه كما في الملف الأصلي. */
import { PART_FRAGMENTS } from "./fragments";
import { PART_ERROR_LOG } from "./errorLog";
import { PART_DOC_TEMPLATES } from "./docTemplates";
import { PART_GENERAL_A } from "./generalA";
import { PART_GENERAL_B } from "./generalB";
import { PART_GENERAL_C } from "./generalC";
import { PART_GENERAL_D } from "./generalD";
import { PART_GENERAL_E } from "./generalE";
import { PART_GENERAL_F } from "./generalF";
import { PART_GENERAL_G } from "./generalG";
import { PART_WAREHOUSES } from "./warehouses";
import { PART_POS } from "./pos";
import { PART_BOM_COST } from "./bomCost";
import { PART_IMPORT_PROGRESS } from "./importProgress";
import { PART_STOCK } from "./stock";

export const EN_FOR_ARABIC_KEYS: Record<string, string> = {
  ...PART_FRAGMENTS,
  ...PART_ERROR_LOG,
  ...PART_DOC_TEMPLATES,
  ...PART_GENERAL_A,
  ...PART_GENERAL_B,
  ...PART_GENERAL_C,
  ...PART_GENERAL_D,
  ...PART_GENERAL_E,
  ...PART_GENERAL_F,
  ...PART_GENERAL_G,
  ...PART_WAREHOUSES,
  ...PART_POS,
  ...PART_BOM_COST,
  ...PART_IMPORT_PROGRESS,
  ...PART_STOCK,
};
