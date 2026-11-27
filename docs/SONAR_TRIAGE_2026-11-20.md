# ترياج SonarQube — 2026-11-20

نتيجة الفحص الكامل لمشروع Mozad ERP على SonarQube Community Build (محلي، مشروع `mozad-erp`).
الحالة قبل الترياج: **187 مشكلة** — 113 bug، 6 vulnerability، 68 code smell.

## ما أُصلح في هذه الجلسة (151 إصلاحًا)

| الفئة | القاعدة | العدد | الإصلاح |
|-------|---------|-------|---------|
| ثغرة حرجة | docker:S6470 | 1 | `backend/Dockerfile`: استبدال `COPY . .` بنسخ صريحة (app + alembic + alembic.ini) — tests/scripts خارج الصورة نهائيًا |
| ثغرة | docker:S6471 | 1 | `frontend/Dockerfile` + nginx.conf + compose: nginx يعمل كمستخدم `nginx` على منفذ 8080 داخلي (الخارجي كما هو 8080) — مُتحقق بحاوية رمادية |
| bug حرج | typescript:S2871 | 2 | `SalesReps.tsx`: مقارنة رقمية صريحة بدل sort نصي |
| bug حرج | typescript:S3923 | 2 | `Boms.tsx` + `Crm.tsx`: حذف ternary ميت (الفرعان متطابقان) بسلوك محفوظ |
| bug حرج | typescript:S6959 | 1 | `CompanyAdmin.tsx`: قيمة ابتدائية لـ reduce |
| bug | typescript:S6439 | 1 | `Lots.tsx`: تحويل الشرط لقيمة منطقية قبل العرض |
| smell حرج | python:S8396 | 32 | حقول `Optional[...]` بلا default في `schemas.py` (30) + `access.py` (2) → `= None` |
| bug | typescript:S9011 | 86 | زر بلا `type` صريح → `type="submit"` لكل أزرار الحفظ داخل النماذج (سلوك مطابق للافتراضي) |
| bug | typescript:S9383 | 20 | promise معلّق → `void` صريح (كلها دوال تلتقط أخطاءها داخليًا: useAction.run، refresh، registerDeviceToken، IIFEs) |
| smell | typescript:S7773 | 3 | `isNaN` العام → `Number.isNaN` (القيم تمر عبر `Number()` أولًا — سلوك مطابق) |
| a11y | typescript:S5256 | 1 | جدول ملخص `hr/Payroll.tsx`: رأس صريح للجدول |

**التحقق:** 522 backend test ✓ + 69 frontend test ✓ + lint 0 errors ✓ + vite build ✓ + tsc mobile ✓ + بناء صورتي Docker وتشغيلهما ✓

## قرارات Won't Fix (مبررة وموثقة)

| القاعدة | المواضع | السبب |
|---------|---------|-------|
| typescript:S5332 (http غير آمن) | `frontend/src/i18n.arkeys.en.ts:95`, `frontend/src/pages/Products.tsx:648` | نص تلميح واجهة يشرح صيغة الروابط المقبولة لصور المنتجات — ليس نداء شبكة |
| typescript:S5332 | `mobile/src/config.ts:5` | عنوان محاكي Android للتطوير (`http://10.0.2.2:8000`) — الإنتاج يستخدم https عبر `apiBaseUrl` خارجي |
| typescript:S1313 (IP مكتوب) | `frontend/src/pages/hr/Attendance.tsx:115,226` | قيمة افتراضية لنموذج جهاز بصمة ZKTeco على الشبكة المحلية — قابلة للتعديل من الواجهة |
| typescript:S9379 (autofocus) | 25 موضعًا | نمط UX مقصود: تركيز أول حقل عند فتح النوافذ المنبثقة في ERP داخلي خلف تسجيل دخول |

## الديون المتبقية النهائية (6) — مجدولة، غير حاجبة

بعد الإصلاحات ووسم الـ wontfix الموثقة أعلاه، رصيد الفحص النهائي: **6 مشاكل فقط** (من 187):

| القاعدة | العدد | الخطورة | الملاحظة |
|---------|-------|---------|----------|
| typescript:S6848 (عنصر غير تفاعلي بمعالج) | 4 | MAJOR | إمكانية وصول: `Layout.tsx:605`, `ProductionOrders.tsx:1010`, `toast.tsx:44`, `ui.tsx:109` — تضيف `role`/`tabIndex` |
| typescript:S6853 (label بلا control مرتبط) | 2 | MAJOR | `Boms.tsx:460`, `LowStock.tsx:296` — ربط `htmlFor` |

**حالة Quality Gate:** `new_violations = 0` ✓ (الكود الجديد نظيف تمامًا). البوابة تظهر ERROR بسبب شرطين خارج نطاق هذا الترياج:
1. `new_coverage = 0%` — تقارير التغطية غير مرصودة لدى Sonar (تحتاج ربط pytest-cov / vitest coverage بالفحص لاحقًا).
2. `new_duplicated_lines_density = 4.8%` — تكرارات CPD في كود آخر 30 يومًا (دين منظوري مجدول).

| القاعدة | العدد | الخطورة | الملاحظة |
|---------|-------|---------|----------|
| typescript:S6848 (عنصر غير تفاعلي بمعالج) | 4 | MAJOR | إمكانية وصول: `Layout.tsx:605`, `ProductionOrders.tsx:1010`, `toast.tsx:44`, `ui.tsx:109` — تضيف `role`/`tabIndex` |
| typescript:S6853 (label بلا control مرتبط) | 2 | MAJOR | `Boms.tsx:460`, `LowStock.tsx:296` — ربط `htmlFor` |
| typescript:S9379 (autofocus) | 25 | MAJOR | قرار wontfix أعلاه (نمط UX مقصود) |
| typescript:S1313 | 2 | MINOR | قرار wontfix أعلاه |

**الخطة:** الـ 6 القابلة للإصلاح (S6848 + S6853) تُدخل ضمن مهام الصيانة العادية؛ والباقي وثّق بقرار.

## إعادة إنتاج الفحص محليًا

```bash
# خادم SonarQube (مرة واحدة — volumes دائمة)
docker run -d --name sonarqube-mozad -p 9000:9000 \
  -v sonarqube-mozad-data:/opt/sonarqube/data \
  -v sonarqube-mozad-ext:/opt/sonarqube/extensions \
  --memory=4g sonarqube:community

# الفحص (بدون .git لتفادي مشكلة fsmonitor socket على macOS)
docker run --rm \
  -e SONAR_HOST_URL="http://host.docker.internal:9000" \
  -e SONAR_TOKEN="<token>" \
  -e SONAR_SCANNER_OPTS="-Dsonar.scm.disabled=true" \
  -v "$PWD/sonar-project.properties:/usr/src/sonar-project.properties" \
  -v "$PWD/backend:/usr/src/backend" \
  -v "$PWD/frontend:/usr/src/frontend" \
  -v "$PWD/mobile:/usr/src/mobile" \
  sonarsource/sonar-scanner-cli:latest
```

لوحة المشروع: http://localhost:9000/dashboard?id=mozad-erp
