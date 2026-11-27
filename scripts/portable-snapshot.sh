#!/bin/sh
# لقطة محمولة كاملة للمشروع على فلاشة/مجلد خارجي — الكود + قاعدة البيانات + صور docker + الإعدادات.
# الاستخدام:
#   sh scripts/portable-snapshot.sh /Volumes/<اسم الفلاشة>            # نسخ مباشر للفلاشة
#   ENCRYPT=1 sh scripts/portable-snapshot.sh /Volumes/<اسم>          # + أرشيف مشفر AES-256 (مستحسن: .env فيه أسرار)
# بدون وجهة: تُجهز اللقطة في /tmp للنسخ اليدوي.
set -e
cd "$(dirname "$0")/.."

DEST=${1:-"/tmp/mozad-portable"}
STAMP=$(date +%Y%m%d-%H%M)
SNAP="$DEST/mozad-portable-$STAMP"

echo "1/6 الكود والتاريخ (git bundle — المستودع كاملًا بكل الفروع)…"
mkdir -p "$SNAP"
git bundle create "$SNAP/code.bundle" --all 2>/dev/null || git bundle create "$SNAP/code.bundle" HEAD

echo "2/6 نسخة قاعدة البيانات الكاملة (من الحاوية العاملة)…"
docker exec ai-erp-system-1-db-1 pg_dump -U erp -d erp_db | gzip > "$SNAP/database-$STAMP.sql.gz"

echo "3/6 صور docker الجاهزة (تشغيل بلا إنترنت ولا بناء)…"
mkdir -p "$SNAP/images"
cp deploy/images/*.tar.gz "$SNAP/images/" 2>/dev/null || echo "  (لا صور محفوظة بعد — شغّل deploy/save-images.sh أولًا)"

echo "4/6 الإعدادات الحيوية…"
cp .env "$SNAP/env.txt" 2>/dev/null && echo "  ⚠️ env.txt يحتوي أسرارًا (SECRET_KEY/كلمات المرور) — شفّر الفلاشة أو خزنها بأمان"
cp docker-compose.yml "$SNAP/"
cp frontend/nginx.conf "$SNAP/nginx.conf" 2>/dev/null || true
cp backend/mypy.ini "$SNAP/" 2>/dev/null || true

echo "5/6 دليل الاستعادة داخل اللقطة…"
cat > "$SNAP/RESTORE.md" << 'EOF'
# استعادة المشروع من هذه اللقطة (على أي جهاز عليه Docker)

1. الكود:
   git clone code.bundle المشروع    # أو: git init && git fetch code.bundle && git checkout
2. الإعدادات:
   انسخ env.txt → .env في جذر المشروع، وdocker-compose.yml وnginx.conf لمكانهما
3. قاعدة البيانات:
   docker compose up -d db
   ثم: cat database-*.sql.gz | gunzip | docker exec -i <حاوية-db> psql -U erp -d erp_db
4. الصور:
   انسخ images/*.tar.gz و: sh deploy/restore-images.sh <تاريخها>  (أو docker load)
5. docker compose up -d --no-build
EOF

echo "6/6 ملخص…"
du -sh "$SNAP"

# أرشيف واحد مشفر اختياري — AES-256 PBKDF2 (يكافئ حماية الأسرار على فلاشة قابلة للضياع)
if [ "$ENCRYPT" = "1" ]; then
  echo "التشفير: أدخل كلمة مرور قوية (لن تظهر):"
  tar -czf - -C "$DEST" "mozad-portable-$STAMP" | openssl enc -aes-256-cbc -pbkdf2 -salt -out "$DEST/mozad-portable-$STAMP.tar.gz.enc"
  echo "✓ أرشيف مشفر: $DEST/mozad-portable-$STAMP.tar.gz.enc (افك بـ: openssl enc -d -aes-256-cbc -pbkdf2 -in <الملف>)"
fi

echo "✓ اللقطة جاهزة: $SNAP"
