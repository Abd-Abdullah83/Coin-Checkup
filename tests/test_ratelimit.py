from api.services.ratelimit import Limiter, client_ip


def test_blocks_after_limit_then_recovers():
    lim = Limiter(3, 60)
    assert [lim.check("a", now=t) for t in (0, 1, 2)] == [None, None, None]
    wait = lim.check("a", now=3)
    assert wait is not None and 55 <= wait <= 60
    assert lim.check("a", now=61) is None                       # the first call has expired


def test_visitors_are_separate():
    lim = Limiter(1, 60)
    assert lim.check("a", now=0) is None and lim.check("b", now=0) is None
    assert lim.check("a", now=1) is not None


def test_client_ip_ignores_faked_forwarded_entries():
    assert client_ip("1.2.3.4, 9.9.9.9", "10.0.0.1") == "9.9.9.9"      # last entry = added by the host's proxy
    assert client_ip(None, "10.0.0.1") == "10.0.0.1"
    assert client_ip("", None) == "unknown"
