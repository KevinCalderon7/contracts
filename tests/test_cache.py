"""cache.py tests. No network: `fetch` is a fake that counts calls."""

import asyncio

import pytest

from cache import Cache, OfflineMiss, make_key


class FakeClock:
    def __init__(self, t: float = 1_000_000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t


class FakeFetch:
    def __init__(self, data):
        self.data = data
        self.calls = 0

    async def __call__(self):
        self.calls += 1
        return self.data


def get(c: Cache, fetch, args=None, ttl_s=3600, tool="search_opportunities"):
    return asyncio.run(c.get_or_fetch(tool, args or {"naics": "541512"}, ttl_s, fetch))


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def online(tmp_path, clock):
    return Cache(tmp_path / "c.sqlite", tmp_path / "fixtures", offline=False, clock=clock)


def test_miss_then_hit(online):
    fetch = FakeFetch({"records": [{"id": "A1"}]})
    first, second = get(online, fetch), get(online, fetch)
    assert (first.source, second.source) == ("live", "cache")
    assert second.data == {"records": [{"id": "A1"}]}
    assert second.cache_hit and not first.cache_hit
    assert fetch.calls == 1


def test_expired_entry_is_refetched(online, clock):
    fetch = FakeFetch({"ok": True})
    get(online, fetch, ttl_s=60)
    clock.t += 61
    assert get(online, fetch, ttl_s=60).source == "live"
    assert fetch.calls == 2


def test_arg_order_does_not_change_key():
    assert make_key("t", {"a": 1, "b": 2}) == make_key("t", {"b": 2, "a": 1})


def test_api_key_is_rejected_as_cache_arg(online):
    with pytest.raises(ValueError, match="api_key"):
        get(online, FakeFetch({}), args={"api_key": "secret"})


def test_failed_fetch_is_not_cached(online):
    async def boom():
        raise RuntimeError("upstream down")

    with pytest.raises(RuntimeError):
        get(online, boom)
    assert get(online, FakeFetch({"ok": True})).source == "live"


def test_offline_serves_fixture_recorded_online(online, tmp_path, clock):
    get(online, FakeFetch({"records": [{"id": "A1"}]}))
    offline = Cache(tmp_path / "other.sqlite", tmp_path / "fixtures", offline=True, clock=clock)
    fetch = FakeFetch({"should": "not be called"})
    result = get(offline, fetch)
    assert result.source == "fixture"
    assert result.data == {"records": [{"id": "A1"}]}
    assert fetch.calls == 0


def test_offline_miss_never_fetches_and_lists_recorded_args(online, tmp_path):
    get(online, FakeFetch({}), args={"naics": "541512"})
    offline = Cache(tmp_path / "c.sqlite", tmp_path / "fixtures", offline=True)
    fetch = FakeFetch({})
    with pytest.raises(OfflineMiss, match='"naics": "541512"'):
        get(offline, fetch, args={"naics": "999999"})
    assert fetch.calls == 0


def test_offline_ignores_sqlite_cache(online, tmp_path):
    # Offline must be deterministic: fixtures only, even if SQLite has the entry.
    get(online, FakeFetch({"ok": True}))
    for f in (tmp_path / "fixtures").rglob("*.json"):
        f.unlink()
    offline = Cache(tmp_path / "c.sqlite", tmp_path / "fixtures", offline=True)
    with pytest.raises(OfflineMiss, match="no fixtures are recorded"):
        get(offline, FakeFetch({}))
