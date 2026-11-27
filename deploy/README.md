# النشر المستقل عن Docker Hub — دليل التشغيل

## لماذا؟
انقطاع شبكة Docker Hub يمنع `docker compose build` لأن BuildKit يطلب بيانات الصور
الأساسية من السجل حتى لو كانت محليًا. هذا المجلد يفصل النظام عن ذلك كليًا.

## المحتويات
| الملف | المحتوى |
|-------|---------|
| `backend-<تاريخ>.tar.gz` | صورة الباك-إند **بآخر كود منشور** (snapshot من الحاوية الحية + python وكل المكتبات) |
| `frontend-<تاريخ>.tar.gz` | صورة الواجهة (nginx + آخر dist) |
| `postgres-16-alpine.tar.gz` | محرك قاعدة البيانات |

## سير العمل

### الاستعادة (جهاز جديد أو بعد عطل)
```bash
sh deploy/restore-images.sh 20261120   # أو تاريخ الحفظ المطلوب
# ثم استعادة قاعدة البيانات من آخر dump في backups/ (إجراء الاستعادة المعتاد)
```
`restore-images.sh` يحمّل الصور ويعيد الوسم بأسماء docker compose ويشغّل الحزمة
بـ `--no-build` — لا يحتاج إنترنت ولا بناء.

### تعديل الكود بدون إنترنت (بناء وراثي)
لا حاجة لإعادة بناء من الصفر — الصورة السابقة تحتوي python وكل المكتبات:
```bash
# الباك-إند: صورة جديدة ترث من صورة الإنتاج الحالية + نسخ الكود الجديد
docker build -t ai-erp-system-1-backend:latest -f - . << 'EOF'
FROM ai-erp-system-1-backend:latest
COPY app /srv/app
EOF
# الواجهة: نسخ dist الجديد فوق صورة nginx القائمة
docker cp frontend/dist/. mozad-erp-frontend:/usr/share/nginx/html/
```

### تحديث ملف الحفظ بعد تغييرات مهمة
```bash
sh deploy/save-images.sh   # يلتقط snapshot جديد بتاريخ اليوم
```
احتفظ بآخر نسختين واحذف الأقدم (`deploy/images/` مستبعد من git — الملفات كبيرة).

## ما لا يشمله هذا المجلد
- **بيانات قاعدة البيانات** (الحجم pgdata) — تُستعاد من dumps في `backups/`
- `node_modules` — بناء الواجهة بالكامل يحتاج npm registry؛ بدون إنترنت استخدم
  أسلوب النسخ (COPY dist) أعلاه
