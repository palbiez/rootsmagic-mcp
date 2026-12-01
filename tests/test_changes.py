import sqlite3

from rootsmagic_mcp.changes import WriteAuthorizationError, WriteExecutor


def test_write_executor_requires_explicit_approval(tmp_path):
    path = tmp_path / "working.rmtree"
    backup = tmp_path / "working.backup.rmtree"
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE PlaceTable (PlaceID INTEGER PRIMARY KEY, Name TEXT, Normalized TEXT)")
    connection.execute("INSERT INTO PlaceTable VALUES (1, 'Berlin', 'Berlin')")
    connection.commit()
    connection.close()
    try:
        WriteExecutor(path).normalize_places(
            [{"place_id": 1, "old_name": "Berlin", "new_name": "Berlin, Deutschland"}],
            backup_path=backup,
            approval="NO",
        )
    except WriteAuthorizationError:
        pass
    else:
        raise AssertionError("write was not blocked")


def test_write_executor_updates_only_verified_old_values(tmp_path):
    path = tmp_path / "working.rmtree"
    backup = tmp_path / "working.backup.rmtree"
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE PlaceTable (PlaceID INTEGER PRIMARY KEY, Name TEXT, Normalized TEXT)")
    connection.execute("INSERT INTO PlaceTable VALUES (1, 'Berlin', 'Berlin')")
    connection.commit()
    connection.close()
    changed = WriteExecutor(path).normalize_places(
        [{"place_id": 1, "old_name": "Berlin", "new_name": "Berlin, Deutschland"}],
        backup_path=backup,
        approval="APPLY_WRITES_TO_WORKING_COPY",
    )
    assert changed == 1
    assert backup.exists()
