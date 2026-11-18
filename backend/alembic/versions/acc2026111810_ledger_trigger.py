"""تريجر اتزان القيود داخل Alembic (تدقيق 2026-11-18):

كان مشغّل توازن القيد (مدين = دائن عبر الصفوف) في backend/scripts/ledger_integrity.sql
يُطبَّق يدويًا خارج تتبع alembic، والتعليق هناك يدّعي تطبيقه تلقائيًا عند الإقلاع من
app.accounting.apply_ledger_integrity — دالة غير موجودة أصلًا. النتيجة: نشرات جديدة
بلا حماية القاعدة. هذه الترحيلة تركّب التريجر ضمن سلسلة الترحيلات نفسها (Postgres فقط —
SQLite في الاختبارات يحميه المحرك المحاسبي في بايثون).

التحقق قبل التطبيق على البيانات الحية: صفر قيود غير متوازنة (انظر scripts/ledger_integrity.sql).

Revision ID: acc2026111810
Revises: po2026111803
Create Date: 2026-11-18 17:00:00.000000
"""
from alembic import op

revision = "acc2026111810"
down_revision = "po2026111803"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return  # SQLite (اختبارات) — التوازن مفروض من AccountingEngine في بايثون
    # DDL ثابت حرفي (بلا أي مدخل خارجي) — تعريف دالة وتريجر اتزان القيود
    op.execute(
        "CREATE OR REPLACE FUNCTION fn_assert_je_balanced() RETURNS trigger AS $$ "
        "DECLARE v_entry BIGINT; v_debit NUMERIC; v_credit NUMERIC; "
        "BEGIN "
        "v_entry := COALESCE(NEW.entry_id, OLD.entry_id); "
        "SELECT COALESCE(SUM(debit), 0), COALESCE(SUM(credit), 0) "
        "INTO v_debit, v_credit "
        "FROM journal_items WHERE entry_id = v_entry; "
        "IF v_debit <> v_credit THEN "
        "RAISE EXCEPTION 'unbalanced journal entry: debit total does not equal credit total'; "
        "END IF; "
        "RETURN NULL; "
        "END; "
        "$$ LANGUAGE plpgsql;"
    )
    op.execute("DROP TRIGGER IF EXISTS tr_je_balanced ON journal_items")
    op.execute(
        "CREATE CONSTRAINT TRIGGER tr_je_balanced "
        "AFTER INSERT OR UPDATE OR DELETE ON journal_items "
        "DEFERRABLE INITIALLY DEFERRED "
        "FOR EACH ROW EXECUTE FUNCTION fn_assert_je_balanced()"
    )


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("DROP TRIGGER IF EXISTS tr_je_balanced ON journal_items")
    op.execute("DROP FUNCTION IF EXISTS fn_assert_je_balanced()")
