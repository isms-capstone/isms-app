"""Check the new migration against a pre-update schema with a live pending link."""
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text


def test_product_directory_migration_roundtrip_keeps_existing_link(monkeypatch):
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "directory_revision", Path(__file__).parents[1] / "alembic/versions/por03_product_directory.py")
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE portal_magic_link (token_hash VARCHAR(64) PRIMARY KEY, email VARCHAR(255))"))
        connection.execute(text("INSERT INTO portal_magic_link VALUES ('old-hash', 'existing@example.org')"))
        monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(connection)))
        for _ in range(2):
            migration.upgrade()
            columns = {c["name"] for c in inspect(connection).get_columns("portal_magic_link")}
            assert {"directory_key", "directory_login", "directory_subject"} <= columns
            assert "portal_login_throttle" in inspect(connection).get_table_names()
            assert connection.execute(text("SELECT email FROM portal_magic_link")).scalar() == "existing@example.org"
            migration.downgrade()
            assert "portal_login_throttle" not in inspect(connection).get_table_names()
            assert {c["name"] for c in inspect(connection).get_columns("portal_magic_link")} == {"token_hash", "email"}
    engine.dispose()


def test_email_context_revision_preserves_existing_link(monkeypatch):
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("email_revision", Path(__file__).parents[1] / "alembic/versions/por04_email_portal.py")
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE portal_magic_link (token_hash VARCHAR(64) PRIMARY KEY)"))
        connection.execute(text("INSERT INTO portal_magic_link VALUES ('existing')"))
        monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(connection)))
        for _ in range(2):
            migration.upgrade()
            assert "directory_contexts" in {c["name"] for c in inspect(connection).get_columns("portal_magic_link")}
            assert connection.execute(text("SELECT token_hash FROM portal_magic_link")).scalar() == "existing"
            migration.downgrade()
            assert {c["name"] for c in inspect(connection).get_columns("portal_magic_link")} == {"token_hash"}
    engine.dispose()
