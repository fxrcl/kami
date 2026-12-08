import base64
import json
import subprocess
from pathlib import Path

from kami import paths
from kami.core.flags import country_code, strip_flags
from kami.core.subscription import Store, Subscription, apply_headers, parse_subscription
from kami.core.xray import build_config

SAMPLE = Path(__file__).resolve().parent / "fixtures" / "sample-config.json"   # обезличенный конфиг сервера


def test_country_code_from_emoji_and_names():
    assert country_code("🇩🇪 Франкфурт ⚡") == "de"
    assert country_code("🇪🇺 Автоматический регион 🔄") == "eu"
    assert country_code("Вена") == "at"
    assert country_code("📶 LTE сервера 👇") is None
    assert strip_flags("🇩🇪 Франкфурт ⚡") == "Франкфурт ⚡"


def test_parse_json_array():
    cfg = json.loads(SAMPLE.read_text("utf-8"))
    servers = parse_subscription(json.dumps([cfg, cfg]).encode(), "u")
    assert len(servers) == 2
    assert servers[0].name == "Франкфурт ⚡" and servers[0].country == "de"
    assert servers[0].id != servers[1].id
    assert servers[0].config["outbounds"][0]["protocol"] == "vless"


def test_parse_base64_links():
    links = ("vless://11111111-2222-3333-4444-555555555555@1.2.3.4:443?type=tcp&security=reality"
             "&pbk=KEY&sid=ab&sni=x.com&fp=chrome&flow=xtls-rprx-vision#%F0%9F%87%B3%F0%9F%87%B1%20Amsterdam\n"
             "trojan://pass@h.com:443?sni=h.com#Вена\n")
    servers = parse_subscription(base64.b64encode(links.encode()))
    assert [s.country for s in servers] == ["nl", "at"]
    ob = servers[0].config["outbounds"][0]
    assert ob["settings"]["vnext"][0]["users"][0]["flow"] == "xtls-rprx-vision"
    assert ob["streamSettings"]["realitySettings"]["publicKey"] == "KEY"


def test_headers():
    s = Subscription(url="https://x/sub")
    apply_headers(s, {"profile-title": "base64:VGVzdFZQTiDinKg=",
                      "subscription-userinfo": "upload=0; download=100; total=300; expire=1804275661",
                      "profile-update-interval": "2"})
    assert s.title.startswith("TestVPN") and s.total == 300 and s.expire == 1804275661


def test_store_roundtrip(tmp_path):
    cfg = json.loads(SAMPLE.read_text("utf-8"))
    st = Store(tmp_path / "d.json")
    st.subscriptions = [Subscription(url="u", title="T", servers=parse_subscription(json.dumps([cfg]).encode()))]
    st.save()
    st2 = Store(tmp_path / "d.json")
    st2.load()
    assert st2.subscriptions[0].servers[0].name == "Франкфурт ⚡"


def test_build_config_valid_for_xray(tmp_path):
    cfg = build_config(json.loads(SAMPLE.read_text("utf-8")), 23456)
    assert [ib["port"] for ib in cfg["inbounds"]] == [23456]
    assert cfg["routing"]["balancers"]
    p = tmp_path / "c.json"
    p.write_text(json.dumps(cfg, ensure_ascii=False), "utf-8")
    out = subprocess.run([str(paths.XRAY_EXE), "run", "-test", "-c", str(p)], capture_output=True, text=True)
    assert "Configuration OK" in out.stdout


def test_ping_config_valid_for_xray(tmp_path):
    from kami.core.ping import build_ping_config, main_outbound
    cfg = json.loads(SAMPLE.read_text("utf-8"))
    servers = parse_subscription(json.dumps([cfg, cfg]).encode(), "u")
    assert main_outbound(cfg)["tag"] == "proxy"
    pc = build_ping_config(servers, [30001, 30002])
    assert [ib["port"] for ib in pc["inbounds"]] == [30001, 30002]
    assert pc["routing"]["rules"][1] == {"inboundTag": ["in1"], "outboundTag": "p1"}
    p = tmp_path / "p.json"
    p.write_text(json.dumps(pc, ensure_ascii=False), "utf-8")
    out = subprocess.run([str(paths.XRAY_EXE), "run", "-test", "-c", str(p)], capture_output=True, text=True)
    assert "Configuration OK" in out.stdout


def test_tun_config_whole_pc():
    from kami.core.xray import build_tun_config
    cfg = build_tun_config({"a": (1001, ["chrome.exe"]), "g": (1002, [])}, "Ethernet", default="g")
    rules = cfg["routing"]["rules"]
    assert rules[0]["outboundTag"] == "direct"                       # свои xray — всегда напрямую
    assert {"process": ["chrome.exe", "chrome"], "outboundTag": "srv-a"} in rules
    assert rules[-1] == {"network": "tcp,udp", "outboundTag": "srv-g"}  # всё остальное — через весь-ПК сервер
    assert not any(r.get("process") == [] for r in rules)
    plain = build_tun_config({"a": (1001, ["chrome.exe"])}, "Ethernet")
    assert plain["routing"]["rules"][-1]["outboundTag"] == "srv-a"


def test_tun_dns_only_in_whole_pc_mode(tmp_path):
    from kami.core.xray import build_tun_config
    per_app = build_tun_config({"a": (1001, ["chrome.exe"])}, "Ethernet")["inbounds"][0]["settings"]
    assert "dns" not in per_app and "autoSystemWfpBlockLeak" not in per_app
    whole = build_tun_config({"g": (1002, [])}, "Ethernet", default="g")
    s = whole["inbounds"][0]["settings"]
    assert s["dns"] == ["1.1.1.1", "8.8.8.8"] and s["autoSystemWfpBlockLeak"] == ["dns"]
    p = tmp_path / "t.json"
    p.write_text(json.dumps(whole), "utf-8")
    out = subprocess.run([str(paths.XRAY_EXE), "run", "-test", "-c", str(p)], capture_output=True, text=True)
    assert "Configuration OK" in out.stdout, out.stdout + out.stderr


def test_tun_without_native_ipv6_has_no_ipv6():
    # без настоящего IPv6 у физического адаптера TUN не должен объявлять IPv6:
    # иначе Windows начинает отдавать AAAA, а «напрямую» по IPv6 выйти некуда (баг с Chrome)
    from kami.core.xray import build_tun_config
    s = build_tun_config({"a": (1001, ["cmd.exe"])}, "Ethernet", ipv6=False)["inbounds"][0]["settings"]
    assert s["gateway"] == ["172.19.77.1/30"]
    assert s["autoSystemRoutingTable"] == ["0.0.0.0/1", "128.0.0.0/1"]
    s6 = build_tun_config({"a": (1001, ["cmd.exe"])}, "Ethernet", ipv6=True)["inbounds"][0]["settings"]
    assert "::/1" in s6["autoSystemRoutingTable"] and len(s6["gateway"]) == 2


def test_inherited_children_of_assigned_console():
    from kami.core.engine import compute_inherited
    procs = [  # (pid, ppid, name)
        (10, 1, "cmd.exe"), (11, 10, "claude.exe"), (12, 11, "node.exe"),   # консоль с VPN -> claude -> node
        (20, 1, "powershell.exe"), (21, 20, "git.exe"),                     # консоль без правила
        (30, 10, "conhost.exe"), (31, 10, "curl.exe"),
        (40, 1, "chrome.exe"),
    ]
    got = compute_inherited({"cmd.exe": "fr", "chrome.exe": "at"}, procs)
    assert got == {"claude.exe": "fr", "node.exe": "fr", "curl.exe": "fr"}  # conhost не наследует
    assert compute_inherited({}, procs) == {}


def test_tun_config_has_api_for_live_rule_updates():
    from kami.core.xray import build_tun_config
    cfg = build_tun_config({"a": (1001, ["cmd.exe"])}, "Ethernet", ipv6=False, api_port=40000)
    assert cfg["api"]["services"] == ["RoutingService"]
    assert cfg["routing"]["rules"][0] == {"inboundTag": ["api-in"], "outboundTag": "api"}
    assert any(ib["tag"] == "api-in" and ib["port"] == 40000 for ib in cfg["inbounds"])


def test_site_from_url():
    from kami.core.sites import site_host
    assert site_host("https://www.youtube.com/watch?v=dQw4w9WgXcQ") == "youtube.com"
    assert site_host("i.ytimg.com") == "i.ytimg.com"
    assert site_host("  HTTP://Claude.AI/new  ") == "claude.ai"
    import pytest
    for bad in ["", "not a url", "https://", "localhost"]:
        with pytest.raises(ValueError):
            site_host(bad)


def test_site_rule_domains_use_geosite_group():
    from kami.core.sites import site_domains
    assert site_domains("youtube.com", "youtube") == ["geosite:youtube", "domain:youtube.com"]
    assert site_domains("example.org", None) == ["domain:example.org"]


def test_tun_config_site_rules_order_and_valid(tmp_path):
    import os
    from kami.core.xray import build_tun_config
    sites = [(["geosite:youtube", "domain:youtube.com"], "a"), (["domain:bad.example"], None)]  # None = блок
    cfg = build_tun_config({"a": (1001, ["cmd.exe"])}, "Ethernet", ipv6=False, api_port=40001, sites=sites)
    tags = [r.get("outboundTag") for r in cfg["routing"]["rules"]]
    assert tags[:5] == ["api", "direct", "block", "srv-a", "srv-a"]       # блок -> сайты -> программы
    assert cfg["routing"]["rules"][2]["domain"] == ["domain:bad.example"]
    p = tmp_path / "s.json"
    p.write_text(json.dumps(cfg), "utf-8")
    env = dict(os.environ, XRAY_LOCATION_ASSET=str(paths.XRAY_DIR))
    out = subprocess.run([str(paths.XRAY_EXE), "run", "-test", "-c", str(p)], capture_output=True, text=True, env=env)
    assert "Configuration OK" in out.stdout, out.stdout + out.stderr


def test_engine_add_site_saves_group_and_validates(tmp_path):
    import pytest
    from kami.core.engine import Engine
    from kami.core.subscription import Server, Store, Subscription
    e = Engine.__new__(Engine)
    e.store = Store(tmp_path / "d.json")
    e.store.subscriptions = [Subscription(url="u", servers=[Server("fr", "Франкфурт", "de", {"outbounds": []})])]
    applied = []
    e.apply = lambda: applied.append(True)
    s = e.add_site("https://www.youtube.com/watch?v=x", "vpn", "fr")
    assert s["host"] == "youtube.com" and s["category"] == "youtube" and s["server"] == "fr"
    assert "ytimg.com" in s["sample"] or s["count"] > 50
    e.add_site("bad.example", "block")
    assert [x["mode"] for x in e.store.sites] == ["vpn", "block"] and applied
    with pytest.raises(ValueError):
        e.add_site("example.org", "vpn", None)                 # без сервера нельзя
    e.add_site("youtube.com", "block")                          # повторный сайт заменяется, не дублируется
    assert [x["host"] for x in e.store.sites].count("youtube.com") == 1
    e.remove_site("bad.example")
    assert [x["host"] for x in e.store.sites] == ["youtube.com"]


ZAPRET_CMD = (r'"C:\z\bin\winws2.exe" --chdir --wf-tcp-out=80,443 --wf-udp-out=443,19294-19344,50000-50100 '
              r'--hostlist="..\lists\list-general.txt" --hostlist-exclude="..\lists\list-exclude.txt" '
              r'--new --hostlist-domains=discord.media,googlevideo.com --ipset="..\lists\ipset-all.txt" '
              r'--new --filter-udp=19294-19344,50000-50100 --filter-l7=discord,stun')


def _zapret_tree(tmp_path):
    (tmp_path / "bin").mkdir()
    lists = tmp_path / "lists"
    lists.mkdir()
    (lists / "list-general.txt").write_text("# comment\n^dns.google\ndiscord.com\nyoutube.com\nexcluded.com\ndomain.example.abc\n", "utf-8")
    (lists / "list-exclude.txt").write_text("excluded.com\n", "utf-8")
    (lists / "ipset-all.txt").write_text("203.0.113.113/32\n1.2.3.0/24\nbad-line\n", "utf-8")
    return str(tmp_path / "bin" / "winws2.exe")


def test_zapret_parse_and_rules(tmp_path):
    from kami.core.zapret import parse_cmdline
    exe = _zapret_tree(tmp_path)
    info = parse_cmdline(ZAPRET_CMD.replace(r"C:\z\bin\winws2.exe", exe))
    assert info.iface is None
    assert set(info.domains) == {"full:dns.google", "domain:discord.com", "domain:youtube.com",
                                 "domain:discord.media", "domain:googlevideo.com"}
    assert info.ips == ["1.2.3.0/24"]                       # заглушка TEST-NET и мусор отброшены
    assert info.udp_ports == "19294-19344,50000-50100"      # 443 (QUIC) не трогаем: его ведут домены
    with_iface = parse_cmdline(ZAPRET_CMD.replace(r"C:\z\bin\winws2.exe", exe).replace("--chdir", "--chdir --wf-iface=9"))
    assert with_iface.iface == 9


def test_zapret_add_iface_keeps_rest():
    from kami.core.zapret import with_iface
    cmd = r'"C:\z\bin\winws2.exe" --chdir --wf-tcp-out=80,443 --hostlist="..\lists\a b.txt"'
    new = with_iface(cmd, 9)
    assert new.startswith(r'"C:\z\bin\winws2.exe" --wf-iface=9 --chdir') and new.endswith(r'--hostlist="..\lists\a b.txt"')
    assert with_iface(new, 12).count("--wf-iface") == 1 and "--wf-iface=12" in with_iface(new, 12)


def test_tun_config_zapret_direct_after_user_sites(tmp_path):
    import os
    from kami.core.xray import build_tun_config
    z = {"domains": ["domain:youtube.com", "full:dns.google"], "ips": ["1.2.3.0/24"], "udp_ports": "19294-19344"}
    cfg = build_tun_config({"a": (1001, ["Discord.exe"])}, "Ethernet", ipv6=False, api_port=40002,
                           sites=[(["domain:ytimg.com"], "a")], zapret=z)
    r = cfg["routing"]["rules"]
    tags = [x.get("outboundTag") for x in r]
    assert tags[:6] == ["api", "direct", "srv-a", "direct", "direct", "direct"]   # свои сайты -> zapret -> программы
    assert r[3]["domain"] == z["domains"] and r[4]["ip"] == z["ips"]
    assert r[5] == {"network": "udp", "port": "19294-19344", "outboundTag": "direct"}
    p = tmp_path / "z.json"
    p.write_text(json.dumps(cfg), "utf-8")
    env = dict(os.environ, XRAY_LOCATION_ASSET=str(paths.XRAY_DIR))
    out = subprocess.run([str(paths.XRAY_EXE), "run", "-test", "-c", str(p)], capture_output=True, text=True, env=env)
    assert "Configuration OK" in out.stdout, out.stdout + out.stderr


def test_engine_zapret_bind_and_restore(tmp_path, monkeypatch):
    from kami.core import engine as E
    from kami.core import zapret as Z
    from kami.core.subscription import Store
    orig = r'"C:\z\bin\winws2.exe" --chdir --wf-tcp-out=443'
    state = {"cmd": orig}
    monkeypatch.setattr(Z, "detect", lambda: Z.ZapretInfo(cmdline=state["cmd"], exe=r"C:\z\bin\winws2.exe",
                                                          iface=Z.parse_cmdline(state["cmd"]).iface, service=True))
    monkeypatch.setattr(Z, "set_service_cmdline", lambda c: state.update(cmd=c))
    monkeypatch.setattr(Z, "physical_ifindex", lambda name: 9)
    monkeypatch.setattr(E, "physical_interface", lambda: "Ethernet")
    e = E.Engine.__new__(E.Engine)
    e.store = Store(tmp_path / "d.json")
    e.zapret, e.zapret_ifindex, e._zapret_checked, e.error = None, None, 0.0, ""
    e.zapret_bind(True)
    assert "--wf-iface=9" in state["cmd"] and e.store.settings["zapret_backup"] == orig
    e.zapret_bind(False)
    assert state["cmd"] == orig and "zapret_backup" not in e.store.settings


def test_ping_does_not_reset_engine_state(monkeypatch, tmp_path):
    # регрессия: конец ping() сбрасывал inherited/игровой маршрутизатор/поля zapret
    from kami.core import engine as eng
    monkeypatch.setattr(eng, "ping_servers", lambda servers, on_result=None: {})
    e = eng.Engine.__new__(eng.Engine)
    e.store = Store(tmp_path / "d.json")
    e.pings, e.pinging, e.error = {}, False, ""
    e.inherited = {"claude.exe": "fr"}
    e.game = object()
    e.zapret_ifindex = 9
    game = e.game
    e.ping()
    assert e.inherited == {"claude.exe": "fr"} and e.game is game and e.zapret_ifindex == 9
