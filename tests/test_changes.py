import sqlite3

from rootsmagic_mcp.changes import ProposalStore, WriteAuthorizationError, WriteExecutor


def test_proposal_preview_validation_and_manual_export(tmp_path):
    store = ProposalStore(tmp_path / "proposals.sqlite")
    proposal_id = store.create("place", "1", {"name": "Berlin"},
                               {"name": "Berlin, Deutschland"}, "Normalisierung prüfen")
    preview = store.get(proposal_id)
    assert preview["changed_fields"] == ["name"]
    assert store.validate(proposal_id)["valid"]
    assert store.approve(proposal_id, "Von Philipp nach RM12-Prüfung freigegeben")["status"] == "approved"
    export = tmp_path / "review.json"
    assert store.export(export, status="approved") == 1
    assert "Berlin, Deutschland" in export.read_text(encoding="utf-8")


def test_pending_proposals_can_be_filtered_for_familysearch_queue(tmp_path):
    store = ProposalStore(tmp_path / "proposals.sqlite")
    store.create("familysearch", "KH8P-FKD", {"status": "old"},
                 {"status": "review"}, "RM12-Prüfung")
    store.create("place", "1", {"name": "Berlin"},
                 {"name": "Berlin, Deutschland"}, "Ortsprüfung")
    assert [row["entity_id"] for row in store.list_pending("familysearch")] == ["KH8P-FKD"]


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


def test_controlled_person_event_place_correction(tmp_path):
    path = tmp_path / "working.rmtree"
    backup = tmp_path / "working.backup.rmtree"
    connection = sqlite3.connect(path)
    connection.executescript("""
        CREATE TABLE NameTable (NameID INTEGER PRIMARY KEY, OwnerID INTEGER, Given TEXT,
            Surname TEXT, GivenMP TEXT, SurnameMP TEXT, IsPrimary INTEGER);
        CREATE TABLE EventTable (EventID INTEGER PRIMARY KEY, Date TEXT, SortDate INTEGER, PlaceID INTEGER);
        CREATE TABLE PlaceTable (PlaceID INTEGER PRIMARY KEY, Name TEXT, Normalized TEXT);
        INSERT INTO NameTable VALUES (1, 3, 'Jessica', 'Barnett', 'Jessica', 'Barnett', 1);
        INSERT INTO EventTable VALUES (2, 'DB+17410000..+00000000..', 1, 4);
        INSERT INTO PlaceTable VALUES (4, 'Virginia, British Colonial America', '');
    """)
    connection.commit()
    connection.close()
    result = WriteExecutor(path).apply_person_name_and_event_correction(
        person_id=3, old_given="Jessica", old_surname="Barnett", new_given="Jessica Lee",
        new_surname="Barnett", event_id=2, old_date="DB+17410000..+00000000..",
        new_date="D.+17400101..+00000000..", new_sort_date=6609068204472926220,
        place_id=4, old_place_name="Virginia, British Colonial America", new_place_name="Virginia",
        backup_path=backup, approval="APPLY_WRITES_TO_WORKING_COPY",
    )
    assert result["place_name"] == "Virginia"
    connection = sqlite3.connect(path)
    assert connection.execute("SELECT Given FROM NameTable WHERE OwnerID=3").fetchone()[0] == "Jessica Lee"
    assert connection.execute("SELECT Date FROM EventTable WHERE EventID=2").fetchone()[0] == "D.+17400101..+00000000.."
    connection.close()
