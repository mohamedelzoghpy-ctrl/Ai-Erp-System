#!/bin/sh
# استعادة صور النظام من deploy/images/ — لا يحتاج إنترنت إطلاقًا.
# الاستخدام: sh deploy/restore-images.sh [التاريخ مثل 20261120]
# بعدها: docker compose up -d --no-build  (البيانات من آخر dump في backups/ حسب إجراء الاستعادة المعتاد)
set -e
cd "$(dirname "$0")/.."

STAMP=${1:? "مرر تاريخ الحفظ: sh deploy/restore-images.sh 20261120"}

echo "1/3 تحميل الصور…"
gunzip -kc "deploy/images/backend-$STAMP.tar.gz" | docker load
gunzip -kc "deploy/images/frontend-$STAMP.tar.gz" | docker load
gunzip -kc "deploy/images/postgres-16-alpine.tar.gz" | docker load

echo "2/3 إعادة الوسم بأسماء docker compose…"
docker tag "ai-erp-system-1-backend:snapshot-$STAMP" "ai-erp-system-1-backend:latest"
docker tag "mozad-erp-frontend:snapshot-$STAMP" "mozad-erp-frontend:local"

echo "3/3 تشغيل الحزمة (بلا بناء — الصور جاهزة)…"
docker compose up -d --no-build
echo "تم ✓ — البيانات: alembic يعمل تلقائيًا عند الإقلاع، واستعادة قاعدة البيانات من آخر dump في backups/ بإجراء الاستعادة المعتاد"
