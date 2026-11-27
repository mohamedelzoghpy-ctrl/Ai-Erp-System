#!/bin/sh
# حفظ صور النظام الحية (الكود المنشور + المكتبات) للنشر والاستعادة بلا إنترنت.
# الاستخدام: sh deploy/save-images.sh
# المخرجات: deploy/images/*.tar.gz — تُستعاد بـ sh deploy/restore-images.sh
set -e
cd "$(dirname "$0")/.."

STAMP=$(date +%Y%m%d)
mkdir -p deploy/images

echo "1/3 التقاط حالة حاويتي التطبيق (يشمل الكود المنشور سريعًا)…"
docker commit ai-erp-system-1-backend-1 "ai-erp-system-1-backend:snapshot-$STAMP"
docker commit mozad-erp-frontend "mozad-erp-frontend:snapshot-$STAMP"

echo "2/3 الحفظ المضغوط (قد يستغرق دقائق)…"
docker save "ai-erp-system-1-backend:snapshot-$STAMP" | gzip > "deploy/images/backend-$STAMP.tar.gz"
docker save "mozad-erp-frontend:snapshot-$STAMP" | gzip > "deploy/images/frontend-$STAMP.tar.gz"
docker save "postgres:16-alpine" | gzip > "deploy/images/postgres-16-alpine.tar.gz"

echo "3/3 تم ✓"
ls -lh deploy/images/ | grep "$STAMP"
echo "الاستعادة: sh deploy/restore-images.sh $STAMP"
