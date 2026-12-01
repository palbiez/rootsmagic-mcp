import sqlite3

from rootsmagic_mcp.database.connection import ReadOnlyDatabase
from rootsmagic_mcp.repository import RootsMagicRepository
from rootsmagic_mcp.relationships import RelationshipRepository
from rootsmagic_mcp.validation import ValidationEngine


def make_database(path):
    connection = sqlite3.connect(path)
    connection.executescript("""
        CREATE TABLE PersonTable (PersonID INTEGER PRIMARY KEY, UniqueID TEXT, Sex TEXT,
          Living INTEGER, IsPrivate INTEGER);
        CREATE TABLE NameTable (NameID INTEGER PRIMARY KEY, OwnerID INTEGER, Surname TEXT,
          Given TEXT, Display TEXT, IsPrimary INTEGER);
        CREATE TABLE FamilyTable (FamilyID INTEGER PRIMARY KEY, FatherID INTEGER, MotherID INTEGER);
        CREATE TABLE ChildTable (RecID INTEGER PRIMARY KEY, ChildID INTEGER, FamilyID INTEGER,
          RelFather INTEGER, RelMother INTEGER, ChildOrder INTEGER);
        CREATE TABLE FamilySearchTable (LinkID INTEGER PRIMARY KEY, rmID INTEGER, fsID TEXT);
    """)
    connection.execute("INSERT INTO PersonTable VALUES (1, 'U1', 'M', 0, 0)")
    connection.execute("INSERT INTO NameTable VALUES (1, 1, 'Albiez', 'Philipp', 'Philipp Albiez', 1)")
    connection.execute("INSERT INTO FamilySearchTable VALUES (1, 1, 'FS-1')")
    connection.commit()
    connection.close()


def test_repository_is_read_only_and_searches(tmp_path):
    path = tmp_path / "test.rmtree"
    make_database(path)
    repository = RootsMagicRepository(ReadOnlyDatabase(path))
    assert repository.search_persons("Albiez")[0]["person_id"] == 1
    assert repository.get_person_by_familysearch_id("FS-1")[0]["unique_id"] == "U1"
    assert repository.database_info()["compatible"] is True


def test_write_is_rejected(tmp_path):
    path = tmp_path / "test.rmtree"
    make_database(path)
    database = ReadOnlyDatabase(path)
    try:
        database.execute("DELETE FROM PersonTable")
    except ValueError:
        pass
    else:
        raise AssertionError("write query was not rejected")


def test_relationship_and_validation_queries(tmp_path):
    path = tmp_path / "test.rmtree"
    make_database(path)
    database = ReadOnlyDatabase(path)
    relationships = RelationshipRepository(database)
    assert relationships.children(1) == []
    report = ValidationEngine(database).report()
    assert report["categories"]["relationship"] == 0
