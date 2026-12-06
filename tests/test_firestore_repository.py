"""FirestoreRepository on its own terms: Firestore's limits, its lazy client and how a repository is chosen.
Runs on an in-memory fake of the client (tests/fake_firestore.py): no emulator, no network."""
import pytest
from fake_firestore import FakeFirestore

from server.config import settings
from server.repository import FirestoreRepository, InMemoryRepository, create_repository


def fake_repo() -> tuple[FirestoreRepository, FakeFirestore]:
    repo = FirestoreRepository(project="demo-fake")
    fake = FakeFirestore()
    repo._client = fake
    return repo, fake


async def test_delete_everything_asks_for_at_most_30_sessions_at_a_time():
    repo, fake = fake_repo()
    for n in range(65):  # two full chunks of 30 and a chunk of 5
        await repo.start_session(f"s{n}", "u1")
        await repo.add_cue_log(f"s{n}", "THREAT")
    fake.in_sizes.clear()
    await repo.delete_user_data("u1")
    assert fake.in_sizes == [30, 30, 5]


async def test_deletes_are_sent_in_batches_below_the_write_limit():
    repo, fake = fake_repo()
    await repo.start_session("s1", "u1")
    for _ in range(500):
        await repo.add_cue_log("s1", "URGENCY")
    deleted = await repo.delete_user_data("u1")
    assert deleted["cue_logs"] == 500 and deleted["sessions"] == 1
    assert fake.batch_sizes == [FirestoreRepository.BATCH_LIMIT, 101]
    assert all(size <= 500 for size in fake.batch_sizes), "Firestore allows 500 writes per batch"
    assert fake.data["cue_logs"] == {} and fake.data["sessions"] == {}


async def test_deleting_for_a_user_with_nothing_sends_no_batch():
    repo, fake = fake_repo()
    assert await repo.delete_user_data("nobody") == {
        "sessions": 0, "cue_logs": 0, "alerts": 0, "contacts": 0, "profile": 0,
    }
    assert fake.batch_sizes == []


async def test_signs_for_a_user_with_no_sessions_need_no_query_at_all():
    repo, fake = fake_repo()
    await repo.counts("nobody")
    assert fake.in_sizes == [], "an empty list of sessions would be an invalid Firestore filter"


async def test_every_stored_record_expires_after_the_retention_window():
    repo, fake = fake_repo()
    await repo.start_session("s1", "u1")
    await repo.add_cue_log("s1", "THREAT")
    await repo.add_alert("u1", "s1", "Possible scam call.", ["THREAT"])
    for collection in ("sessions", "cue_logs", "alerts"):
        [doc] = fake.data[collection].values()
        assert "expireAt" in doc, f"{collection} would never be deleted by TTL"


def test_the_client_is_created_on_first_use_and_only_once(monkeypatch):
    made: list[str | None] = []

    class FakeAsyncClient:
        def __init__(self, project: str | None = None) -> None:
            made.append(project)

    monkeypatch.setattr("google.cloud.firestore.AsyncClient", FakeAsyncClient)
    repo = FirestoreRepository(project="demo-lazy")
    assert made == [] and repo._client is None, "building a repository must not touch the network"
    first = repo.db
    assert repo.db is first and made == ["demo-lazy"]


def test_the_project_comes_from_the_settings_when_not_given():
    assert FirestoreRepository(project="explicit")._project == "explicit"
    assert FirestoreRepository()._project == (settings.project or None)


def test_retention_follows_the_argument():
    assert FirestoreRepository(retention_days=3).retention.days == 3
    assert InMemoryRepository(retention_days=2).retention.days == 2


@pytest.mark.parametrize(("kind", "expected"), [("memory", InMemoryRepository), ("firestore", FirestoreRepository)])
def test_the_repository_is_chosen_by_name(kind, expected):
    assert isinstance(create_repository(kind), expected)


def test_an_unknown_repository_name_is_refused_with_the_valid_choices():
    with pytest.raises(ValueError, match="use memory or firestore"):
        create_repository("sqlite")
