import threading

import pytest

from eng_insights import db, identity
from eng_insights.identity import DiscoveryResult, discover_engineers
from eng_insights.models import CommitRecord


@pytest.fixture
def add(db_conn):
    """Add commits by (name, email) pairs, each a day after the last."""
    repo_id = db.register_repo(db_conn, "https://github.com/a/b.git", "x")
    count = 0

    def _add(*authors):
        nonlocal count
        for name, email in authors:
            count += 1
            when = f"2026-01-{count:02}T09:00:00+00:00"
            db.insert_commit(db_conn, repo_id, CommitRecord(str(count), (), name, email, when, "m"))
        db_conn.commit()

    return _add


def discover(conn):
    with conn:
        return discover_engineers(conn)


def people(conn):
    """{display name: set of emails}; names are unique in tests that use this."""
    return {e["display_name"]: set(e["emails"].split(", ")) for e in identity.list_engineers(conn)}


def ids(conn):
    return {e["display_name"]: e["id"] for e in identity.list_engineers(conn)}


def snapshot(conn):
    return [
        [tuple(r) for r in conn.execute(f"SELECT * FROM {t} ORDER BY 1")]
        for t in ("engineers", "engineer_emails")
    ]


# Discovery


def test_most_used_name_wins_and_email_case_is_ignored(db_conn, add):
    add(("Al", "Alice@Example.com"), ("Alice", "alice@example.com"), ("Alice", "ALICE@example.com"))
    assert discover(db_conn) == DiscoveryResult(1, 0)
    assert people(db_conn) == {"Alice": {"alice@example.com"}}


def test_name_tie_goes_to_the_most_recent(db_conn, add):
    add(("Old", "a@x.com"), ("New", "a@x.com"))
    discover(db_conn)
    assert list(people(db_conn)) == ["New"]


def test_missing_name_falls_back_to_the_email(db_conn, add):
    add(("", "a@x.com"))
    discover(db_conn)
    assert list(people(db_conn)) == ["a@x.com"]


def test_discovery_is_idempotent(db_conn, add):
    add(("Alice", "a@x.com"), ("Bob", "b@x.com"))
    assert discover(db_conn).created == 2
    before = snapshot(db_conn)
    assert discover(db_conn) == DiscoveryResult(0, 0)
    assert snapshot(db_conn) == before


def test_noreply_forms_share_an_engineer(db_conn, add):
    add(
        ("al", "1234+Alice@users.noreply.github.com"),
        ("ally", "alice@users.noreply.github.com"),
        ("bob", "2+bob@users.noreply.github.com"),
        ("al", "alice@example.com"),
    )
    assert discover(db_conn) == DiscoveryResult(3, 0)
    assert {
        "1234+alice@users.noreply.github.com",
        "alice@users.noreply.github.com",
    } in people(db_conn).values()


def test_full_names_merge_ignoring_case_and_spacing(db_conn, add):
    add(("Kevin Deldycke", "k@x.com"), (" kevin  deldycke ", "kd@y.com"))
    assert discover(db_conn) == DiscoveryResult(1, 1)


def test_single_word_names_do_not_merge(db_conn, add):
    add(("alice", "a@x.com"), ("alice", "a@y.com"))
    assert discover(db_conn) == DiscoveryResult(2, 0)


def test_emails_linked_through_a_third_all_merge(db_conn, add):
    add(("Ann Lee", "1@x.com"), ("Ann Smith", "2@x.com"))
    add(("Ann Lee", "3@x.com"), ("Ann Smith", "3@x.com"))
    assert discover(db_conn) == DiscoveryResult(1, 2)


def test_new_email_joins_an_existing_engineer(db_conn, add):
    add(("Dan Sully", "d@x.com"))
    discover(db_conn)
    with db_conn:
        identity.rename_engineer(db_conn, 1, "Daniel")
    add(("Dan Sully", "d@y.com"))
    assert discover(db_conn) == DiscoveryResult(0, 1)
    assert people(db_conn) == {"Daniel": {"d@x.com", "d@y.com"}}


def test_a_new_email_never_merges_two_existing_engineers(db_conn, add):
    add(("Ann Lee", "a@x.com"), ("Bo Chan", "b@x.com"))
    discover(db_conn)
    add(("Ann Lee", "c@x.com"), ("Bo Chan", "c@x.com"))
    assert discover(db_conn).created == 0
    assert len(people(db_conn)) == 2


def test_unmerged_email_stays_separate(db_conn, add):
    add(("Ann Lee", "a@x.com"), ("Ann Lee", "b@x.com"))
    discover(db_conn)
    with db_conn:
        new_id = identity.unmerge_email(db_conn, "B@x.com")
    assert discover(db_conn) == DiscoveryResult(0, 0)
    emails = {e["id"]: e["emails"] for e in identity.list_engineers(db_conn)}
    assert emails == {1: "a@x.com", new_id: "b@x.com"}


def test_real_click_authors(db_conn, add):
    bots = [
        "27856297+dependabot-preview[bot]", "49699333+dependabot[bot]",
        "66853113+pre-commit-ci[bot]", "117423508+pre-commit-ci-lite[bot]",
    ]  # fmt: skip
    add(
        ("Kevin Deldycke", "kevin@deldycke.com"),
        ("Kevin Deldycke", "kdeldycke@users.noreply.github.com"),
        *[(b.split("+")[1], f"{b}@users.noreply.github.com") for b in bots],
    )
    assert discover(db_conn) == DiscoveryResult(5, 1)
    flags = {e["display_name"]: e["is_bot"] for e in identity.list_engineers(db_conn)}
    assert flags.pop("Kevin Deldycke") == 0
    assert list(flags.values()) == [1, 1, 1, 1]


def test_bots_are_not_merged_by_name(db_conn, add):
    add(("Release Helper", "1+rel[bot]@users.noreply.github.com"), ("Release Helper", "r@x.com"))
    assert discover(db_conn) == DiscoveryResult(2, 0)


def test_manual_changes_survive_discovery(db_conn, add):
    add(("Alice", "a@x.com"), ("Bob", "b@x.com"), ("dependabot", "d@x.com"))
    discover(db_conn)
    known = ids(db_conn)
    with db_conn:
        identity.merge_engineers(db_conn, known["Alice"], known["Bob"])
        identity.set_bot(db_conn, known["Alice"], True)
        identity.set_bot(db_conn, known["dependabot"], False)
        identity.rename_engineer(db_conn, known["Alice"], "Alice Example")
    before = snapshot(db_conn)
    add(("Bob", "b@x.com"), ("dependabot", "d@x.com"))
    assert discover(db_conn) == DiscoveryResult(0, 0)
    assert snapshot(db_conn) == before


def test_simultaneous_discoveries_do_not_clash(tmp_path):
    path = tmp_path / "ei.db"
    conn = db.connect(path, wal=True)
    db.init_schema(conn)
    with conn:
        repo_id = db.register_repo(conn, "u", "x")
        for n in range(200):
            commit = CommitRecord(str(n), (), f"n{n}", f"{n}@x.com", "2026-01-01", "m")
            db.insert_commit(conn, repo_id, commit)
    results, gate = [], threading.Barrier(4)

    def work():
        own = db.connect(path, wal=True)
        gate.wait()
        try:
            results.append(discover(own).created)
        except Exception as exc:  # noqa: BLE001 - reported by the assertion below
            results.append(exc)
        finally:
            own.close()

    threads = [threading.Thread(target=work) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    conn.close()
    assert sorted(results, key=str) == [0, 0, 0, 200]


# Managing engineers


def test_merge_keeps_the_survivors_name_and_flag(db_conn, add):
    add(("Alice", "a@x.com"), ("renovate", "r@x.com"))
    discover(db_conn)
    known = ids(db_conn)
    with db_conn:
        identity.merge_engineers(db_conn, known["Alice"], known["renovate"])
    [row] = identity.list_engineers(db_conn)
    assert (row["display_name"], row["is_bot"], row["commit_count"]) == ("Alice", 0, 2)


@pytest.mark.parametrize(
    ("call", "message"),
    [
        (lambda c: identity.merge_engineers(c, 1, 1), "itself"),
        (lambda c: identity.merge_engineers(c, 1, 99), "99"),
        (lambda c: identity.merge_engineers(c, 99, 1), "99"),
        (lambda c: identity.unmerge_email(c, "nobody@x.com"), "unknown email"),
        (lambda c: identity.unmerge_email(c, "a@x.com"), "only email"),
        (lambda c: identity.rename_engineer(c, 99, "X"), "99"),
        (lambda c: identity.rename_engineer(c, 1, "  "), "empty"),
        (lambda c: identity.set_bot(c, 99, True), "99"),
    ],
)
def test_invalid_changes_raise_and_change_nothing(db_conn, add, call, message):
    add(("Alice", "a@x.com"), ("Bob", "b@x.com"))
    discover(db_conn)
    before = snapshot(db_conn)
    with pytest.raises(ValueError, match=message), db_conn:
        call(db_conn)
    assert snapshot(db_conn) == before
