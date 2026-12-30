"""Per-site policy parity: confirm list, financial extra confirm,
private host band, subdomain niyam, host normalize."""

from shopping_ai.browser_agent_policy import (
    SitePermissions,
    decide_site_access,
    is_financial_host,
    is_private_host,
    normalize_host,
)


def test_normalize_host_forms():
    assert normalize_host("https://Example.COM/path?q=1") == "example.com"
    assert normalize_host("www.example.com.") == "example.com"
    assert normalize_host("shop.example") == "shop.example"
    assert normalize_host("bad host") == ""
    assert normalize_host("example") == ""
    assert normalize_host("") == ""


def test_block_and_confirm_cover_subdomains_allow_is_exact():
    blocked = decide_site_access(
        "https://sub.bad.example",
        SitePermissions(blocked_hosts={"bad.example"}),
    )
    assert not blocked.allowed
    confirm = decide_site_access(
        "https://sub.shop.example",
        SitePermissions(confirm_hosts={"shop.example"}),
    )
    assert confirm.allowed and confirm.needs_confirmation
    # Allow exact hai: subdomain ko apne aap izaazat nahi milti.
    sub = decide_site_access(
        "https://sub.shop.example",
        SitePermissions(allowed_hosts={"shop.example"}),
    )
    assert not sub.allowed and sub.needs_confirmation


def test_financial_extra_confirm_even_when_allowed():
    decision = decide_site_access(
        "https://mybank.example",
        SitePermissions(allowed_hosts={"mybank.example"}),
    )
    assert decision.allowed and decision.needs_confirmation
    assert is_financial_host("paytm.example")
    assert not is_financial_host("shop.example")


def test_private_hosts_always_blocked():
    for url in (
        "http://127.0.0.1/admin",
        "http://192.168.1.1",
        "http://10.0.0.5",
        "http://172.16.0.9",
        "http://169.254.169.254/latest/meta-data",
        "http://localhost:8000",
        "http://router.local",
        "http://db.internal",
    ):
        decision = decide_site_access(
            url,
            SitePermissions(
                allowed_hosts={
                    "127.0.0.1",
                    "192.168.1.1",
                    "localhost",
                }
            ),
        )
        assert not decision.allowed, url
    assert is_private_host("8.8.8.8") is False


def test_confirm_list_beats_allowlist_gate():
    decision = decide_site_access(
        "https://other.example",
        SitePermissions(
            allowed_hosts={"shop.example"},
            confirm_hosts={"other.example"},
        ),
    )
    assert decision.allowed and decision.needs_confirmation


def test_block_beats_allow_and_confirm():
    decision = decide_site_access(
        "https://shop.example",
        SitePermissions(
            allowed_hosts={"shop.example"},
            blocked_hosts={"shop.example"},
            confirm_hosts={"shop.example"},
        ),
    )
    assert not decision.allowed


def test_www_form_is_same_site_for_allow():
    assert normalize_host("https://www.shop.example/x") == "shop.example"
    decision = decide_site_access(
        "https://www.shop.example",
        SitePermissions(allowed_hosts={"shop.example"}),
    )
    assert decision.allowed and not decision.needs_confirmation
