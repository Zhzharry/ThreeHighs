"""Apply both directions of the new migration on a disposable legacy database."""

from pathlib import Path

from flask_migrate import downgrade, upgrade
from sqlalchemy import inspect
from test_admin_food_values import FoodConfig
from app import create_app
from app.extensions import db
from app.models import MedicalReport


def test_report_migration_preserves_old_upload(monkeypatch):
    class MigrationConfig(FoodConfig):
        AUTO_CREATE_TABLES = False

    monkeypatch.setattr("logging.config.fileConfig", lambda *args, **kwargs: None)
    directory = str(Path(__file__).resolve().parents[1] / "migrations")
    with create_app(MigrationConfig).app_context():
        upgrade(directory, revision="f20000000001")
        with db.engine.begin() as conn:
            conn.execute(
                db.text(
                    "INSERT INTO medical_reports (user_id,file_name,file_type,report_date,uploaded_at) "
                    "VALUES (1,'old.pdf','pdf','2025-01-01',CURRENT_TIMESTAMP)"
                )
            )
        upgrade(directory, revision="f30000000001")
        row = MedicalReport.query.one()
        assert row.extraction_notes is None and row.file_name == "old.pdf"
        row.extraction_notes = ["第 1 页 · PDF 文字层"]
        db.session.commit()
        db.session.remove()
        assert MedicalReport.query.one().extraction_notes == ["第 1 页 · PDF 文字层"]
        db.session.remove()
        downgrade(directory, revision="f20000000001")
        assert "extraction_notes" not in {
            c["name"] for c in inspect(db.engine).get_columns("medical_reports")
        }
        assert (
            db.session.scalar(db.text("SELECT file_name FROM medical_reports"))
            == "old.pdf"
        )
