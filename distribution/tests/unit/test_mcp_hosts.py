from mcp.server.transport_security import TransportSecurityMiddleware, TransportSecuritySettings

from agentos_distribution.api.mcp import host_patterns


def test_port_wildcards_also_admit_hosts_on_the_default_port() -> None:
    patterns = host_patterns(("agents.example.com:*", "gateway", "gateway:*"))
    assert patterns == ["agents.example.com:*", "gateway", "gateway:*", "agents.example.com"]
    guard = TransportSecurityMiddleware(
        TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=patterns)
    )
    hosts = (
        "agents.example.com",
        "agents.example.com:443",
        "evil.example.com",
        "agents.example.com.evil.net",
    )
    assert [guard._validate_host(host) for host in hosts] == [True, True, False, False]
