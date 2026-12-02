"""The client on a stand-in of the API: what it asks, what it unpacks, how it fails, what it keeps."""
import socket
import time

import pytest

from flask_datacircle import USER_AGENT, DatacircleClient, DatacircleError, MemoryCache

APIS = [{"api": "Employee email", "slug": "email-finder"}]


def client(stand_in, **kwargs):
    return DatacircleClient(base_url=stand_in.url, cache=kwargs.pop("cache", None), **kwargs)


def test_gzip_asked_and_unpacked(stand_in):
    stand_in.answer((200, APIS))
    assert client(stand_in).list_apis() == APIS
    path, headers = stand_in.asked[0]
    assert path == "/v1/apis" and headers["Accept-Encoding"] == "gzip" and headers["User-Agent"] == USER_AGENT


def test_plain_answer(stand_in):
    stand_in.answer((200, APIS, {"plain": True}))
    assert client(stand_in).list_apis() == APIS


def test_parameters(stand_in):
    stand_in.answer((200, {"plans": []}))
    c = client(stand_in)
    c.best_plans("email finder/x", limit=3)
    c.search_plans(api="email-finder", query="bright data", sort="price", limit=5, offset=10)
    c.search_plans(query="")
    c.provider("bright-data", plans="none")
    assert [p for p, _ in stand_in.asked] == [
        "/v1/apis/email%20finder%2Fx/best?limit=3",
        "/v1/plans?api=email-finder&query=bright+data&sort=price&limit=5&offset=10",
        "/v1/plans",
        "/v1/providers/bright-data?plans=none",
    ]


def test_404_in_the_api_words(stand_in):
    stand_in.answer((404, {"error": "no API has the slug nope", "slugs": ["email-finder"]}))
    with pytest.raises(DatacircleError) as raised:
        client(stand_in).best_plans("nope")
    e = raised.value
    assert (e.status, e.api_status, e.message, e.body["slugs"]) == (404, 404, "no API has the slug nope", ["email-finder"])


def test_400(stand_in):
    stand_in.answer((400, {"error": "limit is 1 to 50"}))
    with pytest.raises(DatacircleError) as raised:
        client(stand_in).search_plans(limit=99)
    assert raised.value.status == 400 and raised.value.message == "limit is 1 to 50"


def test_429_waited_once(stand_in):
    stand_in.answer((429, {"error": "slow down"}, {"Retry-After": "1"}), (200, APIS))
    started = time.monotonic()
    assert client(stand_in).list_apis() == APIS
    assert time.monotonic() - started >= 1 and len(stand_in.asked) == 2


def test_429_twice(stand_in):
    stand_in.answer((429, {"error": "slow down"}, {"Retry-After": "1"}))
    with pytest.raises(DatacircleError) as raised:
        client(stand_in).list_apis()
    assert raised.value.status == 429 and raised.value.retry_after == "1" and len(stand_in.asked) == 2


def test_429_past_the_timeout(stand_in):
    stand_in.answer((429, {"error": "slow down"}, {"Retry-After": "30"}))
    started = time.monotonic()
    with pytest.raises(DatacircleError) as raised:
        client(stand_in, timeout=5).list_apis()
    assert raised.value.retry_after == "30" and time.monotonic() - started < 2 and len(stand_in.asked) == 1


def test_500(stand_in):
    stand_in.answer((500, {"error": "down"}))
    with pytest.raises(DatacircleError) as raised:
        client(stand_in).list_apis()
    assert raised.value.status == 502 and raised.value.api_status == 500


def test_html(stand_in):
    stand_in.answer((200, b"<html>hi</html>", {"Content-Type": "text/html"}))
    with pytest.raises(DatacircleError) as raised:
        client(stand_in).list_apis()
    assert raised.value.status == 502


def test_refused_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    with pytest.raises(DatacircleError) as raised:
        DatacircleClient(base_url=f"http://127.0.0.1:{port}/v1", cache=None).list_apis()
    assert raised.value.status == 502 and raised.value.api_status is None


def test_timeout(stand_in):
    stand_in.answer((200, APIS))
    stand_in.delay = 2
    with pytest.raises(DatacircleError) as raised:
        client(stand_in, timeout=0.5).list_apis()
    assert raised.value.status == 504


def test_memory_cache_by_default(stand_in):
    stand_in.answer((200, APIS))
    c = DatacircleClient(base_url=stand_in.url)
    assert isinstance(c.cache, MemoryCache)
    assert c.list_apis() == c.list_apis() == APIS and len(stand_in.asked) == 1
    c.best_plans("email-finder", limit=2)
    assert len(stand_in.asked) == 2


def test_refusals_not_kept(stand_in):
    stand_in.answer((404, {"error": "no"}), (200, APIS))
    c = DatacircleClient(base_url=stand_in.url)
    with pytest.raises(DatacircleError):
        c.list_apis()
    assert c.list_apis() == APIS and len(stand_in.asked) == 2


def test_no_cache(stand_in):
    stand_in.answer((200, APIS))
    c = client(stand_in)
    c.list_apis()
    c.list_apis()
    assert len(stand_in.asked) == 2


def test_cache_timeout_zero_keeps_nothing(stand_in):
    stand_in.answer((200, APIS))
    c = DatacircleClient(base_url=stand_in.url, cache_timeout=0)
    c.list_apis()
    c.list_apis()
    assert len(stand_in.asked) == 2


def test_a_cache_of_your_own(stand_in):
    class Kept:
        def __init__(self):
            self.kept, self.timeouts = {}, []

        def get(self, key):
            return self.kept.get(key)

        def set(self, key, value, timeout=None):
            self.kept[key] = value
            self.timeouts.append(timeout)

    stand_in.answer((200, APIS))
    kept = Kept()
    c = DatacircleClient(base_url=stand_in.url, cache=kept, cache_timeout=60)
    c.list_apis()
    c.list_apis()
    assert len(stand_in.asked) == 1 and kept.timeouts == [60]


def test_a_cache_down_never_stops_a_call(stand_in):
    class Down:
        def get(self, key):
            raise ConnectionError("down")

        def set(self, key, value, timeout=None):
            raise ConnectionError("down")

    stand_in.answer((200, APIS))
    assert DatacircleClient(base_url=stand_in.url, cache=Down()).list_apis() == APIS


def test_memory_cache_bounds():
    cache = MemoryCache(max_bytes=10)
    cache.set("a", b"12345")
    cache.set("b", b"12345")
    cache.set("c", b"123")
    assert cache.get("a") is None and cache.get("b") == b"12345" and cache.get("c") == b"123"
    cache.set("big", b"x" * 11)
    assert cache.get("big") is None
    cache.set("d", b"1", timeout=1)
    time.sleep(1.1)
    assert cache.get("d") is None
