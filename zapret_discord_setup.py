#!/usr/bin/env python3
"""
zapret-discord-linux — Автоустановщик zapret (nfqws) для Discord Voice/Screen Share и YouTube на Linux.
Поддерживает работу как отдельно, так и поверх TUN VPN (Clash Verge / ClashVergeAI / mihomo / sing-box).

Использование:
  sudo python3 zapret_discord_setup.py
  sudo python3 zapret_discord_setup.py --no-clash
  sudo python3 zapret_discord_setup.py --clash-config /path/to/config.yaml
  sudo python3 zapret_discord_setup.py --iface enp5s0 --exclude-ips 1.2.3.4,5.6.7.8
  sudo python3 zapret_discord_setup.py --uninstall
"""
import argparse
import ipaddress
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request

ZAPRET_VERSION = "v72.13"
ZAPRET_TAR_URL = f"https://github.com/bol-van/zapret/releases/download/{ZAPRET_VERSION}/zapret-{ZAPRET_VERSION}.tar.gz"
OPT = "/opt/zapret-discord"
ZAPRET_SVC = "zapret-discord.service"
QNUM = 200
REPO_DIR = os.path.dirname(os.path.abspath(__file__))

DEFAULT_CLASH_CONFIGS = [
    "/etc/clash-verge-ai/config.yaml",
    "/etc/mihomo/config.yaml",
    "/etc/clash/config.yaml",
]
DEFAULT_MIHOMO_BINS = [
    "/usr/local/bin/mihomo",
    "/usr/bin/mihomo",
    "/usr/local/bin/clash-meta",
]
TUN_IFACE_PREFIXES = ("Clash", "clash", "tun", "utun", "Meta", "singbox", "wg", "tailscale", "docker", "br-", "virbr", "lo")


def sh(cmd, check=True):
    r = subprocess.run(cmd, shell=True, text=True, capture_output=True)
    if check and r.returncode != 0:
        raise RuntimeError(f"Command failed ({r.returncode}): {cmd}\n{r.stdout}\n{r.stderr}")
    return r


def detect_arch():
    m = platform.machine().lower()
    if m in ("x86_64", "amd64"):
        return "linux-x86_64"
    if m in ("aarch64", "arm64"):
        return "linux-arm64"
    if m.startswith("armv7"):
        return "linux-arm"
    raise RuntimeError(f"Unsupported CPU architecture: {m}")


def detect_uplink():
    r = sh("ip -4 route show default", check=False)
    for line in r.stdout.splitlines():
        m = re.search(r"\bdev\s+(\S+)", line)
        if m:
            dev = m.group(1)
            if not dev.startswith(TUN_IFACE_PREFIXES):
                return dev
    # Fallback: first UP non-TUN ethernet/wifi interface
    r2 = sh("ip -o link show up", check=False)
    for line in r2.stdout.splitlines():
        parts = line.split(":")
        if len(parts) >= 2:
            dev = parts[1].strip().split("@")[0]
            if not dev.startswith(TUN_IFACE_PREFIXES):
                return dev
    raise RuntimeError("Could not auto-detect uplink network interface; pass --iface <name>")


def find_clash_config(explicit_path):
    if explicit_path:
        return explicit_path if os.path.exists(explicit_path) else None
    for p in DEFAULT_CLASH_CONFIGS:
        if os.path.exists(p):
            return p
    return None


def find_mihomo_bin():
    for p in DEFAULT_MIHOMO_BINS:
        if os.path.exists(p) and os.access(p, os.X_OK):
            return p
    return shutil.which("mihomo")


def extract_proxy_ips_from_clash(cfg_path):
    ips = set()
    if not cfg_path or not os.path.exists(cfg_path):
        return ips
    try:
        import yaml
        with open(cfg_path, "r", encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
        for pr in cfg.get("proxies") or []:
            srv = str(pr.get("server", "")).strip()
            try:
                ipaddress.IPv4Address(srv)
                ips.add(srv)
            except Exception:
                pass
    except Exception:
        pass
    return ips


def uninstall(clash_cfg_path):
    print("[*] Откат и удаление zapret-discord...")
    sh(f"systemctl disable --now {ZAPRET_SVC}", check=False)
    sh("nft delete table inet zapret_discord", check=False)
    sh("ip rule del pref 8000 fwmark 0x40000000/0x40000000 lookup main", check=False)
    unit_file = f"/etc/systemd/system/{ZAPRET_SVC}"
    if os.path.exists(unit_file):
        os.remove(unit_file)
        sh("systemctl daemon-reload", check=False)
    if clash_cfg_path:
        bak = clash_cfg_path + ".bak_pre_zapret"
        if os.path.exists(bak):
            shutil.copy2(bak, clash_cfg_path)
            os.chmod(clash_cfg_path, 0o600)
            sh("systemctl restart clash-verge-ai.service 2>/dev/null || systemctl restart mihomo.service 2>/dev/null || true", check=False)
            print(f"[OK] Конфиг Clash/mihomo восстановлен из {bak}")
    if os.path.isdir(OPT):
        shutil.rmtree(OPT, ignore_errors=True)
    print("[OK] Удаление завершено.")


def download_nfqws(arch):
    os.makedirs(f"{OPT}/bin", exist_ok=True)
    nfqws_dst = f"{OPT}/nfqws"
    if os.path.exists(nfqws_dst) and os.access(nfqws_dst, os.X_OK):
        print(f"[*] Используем уже установленный {nfqws_dst}")
        return nfqws_dst

    print(f"[*] Скачиваем bol-van/zapret {ZAPRET_VERSION} ({arch})...")
    with tempfile.TemporaryDirectory() as tmp:
        tgz = os.path.join(tmp, "zapret.tar.gz")
        req = urllib.request.Request(ZAPRET_TAR_URL, headers={"User-Agent": "zapret-discord-linux"})
        with urllib.request.urlopen(req, timeout=45) as resp, open(tgz, "wb") as out:
            shutil.copyfileobj(resp, out)
        with tarfile.open(tgz, "r:gz") as tar:
            members = tar.getmembers()
            nfqws_member = None
            for m in members:
                if m.name.endswith(f"/binaries/{arch}/nfqws"):
                    nfqws_member = m
                elif "/files/fake/" in m.name and m.name.endswith(".bin") and m.isfile():
                    fn = os.path.basename(m.name)
                    with tar.extractfile(m) as src, open(f"{OPT}/bin/{fn}", "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    os.chmod(f"{OPT}/bin/{fn}", 0o644)
            if not nfqws_member:
                raise RuntimeError(f"nfqws binary for {arch} not found in archive")
            with tar.extractfile(nfqws_member) as src, open(nfqws_dst, "wb") as dst:
                shutil.copyfileobj(src, dst)
            os.chmod(nfqws_dst, 0o755)
    print(f"[OK] Установлен {nfqws_dst}")
    return nfqws_dst


def stage_assets():
    os.makedirs(f"{OPT}/bin", exist_ok=True)
    os.makedirs(f"{OPT}/lists", exist_ok=True)
    shutil.copy2(os.path.abspath(__file__), f"{OPT}/setup.py")
    os.chmod(f"{OPT}/setup.py", 0o755)

    payload_src = os.path.join(REPO_DIR, "payloads")
    if os.path.isdir(payload_src):
        for fn in os.listdir(payload_src):
            if fn.endswith(".bin"):
                shutil.copy2(os.path.join(payload_src, fn), f"{OPT}/bin/{fn}")
                os.chmod(f"{OPT}/bin/{fn}", 0o644)

    lists_src = os.path.join(REPO_DIR, "lists")
    if os.path.isdir(lists_src):
        for fn in os.listdir(lists_src):
            if fn.endswith(".txt"):
                data = open(os.path.join(lists_src, fn), "rb").read().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
                with open(f"{OPT}/lists/{fn}", "wb") as f:
                    f.write(data)
                os.chmod(f"{OPT}/lists/{fn}", 0o644)

    lg_path = f"{OPT}/lists/list-general.txt"
    existing = set(open(lg_path).read().splitlines()) if os.path.exists(lg_path) else set()
    must_have = [
        "discord.com", "discord.gg", "discord.media", "discordapp.com", "discordapp.net",
        "discordcdn.com", "discord.co", "discordstatus.com", "dis.gd", "gateway.discord.gg",
        "youtube.com", "googlevideo.com", "ytimg.com", "youtu.be", "yt3.ggpht.com", "youtubei.googleapis.com",
    ]
    with open(lg_path, "a") as f:
        for d in must_have:
            if d not in existing:
                f.write(d + "\n")


def write_nft_scripts(iface, exclude_ips):
    excl = sorted(exclude_ips | {"10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8"})
    excl_str = ", ".join(excl)
    nft_up = f"""#!/usr/bin/env bash
set -euo pipefail
modprobe nft_queue 2>/dev/null || true
modprobe nfnetlink_queue 2>/dev/null || true
ip rule del pref 8000 fwmark 0x40000000/0x40000000 lookup main 2>/dev/null || true
ip rule add pref 8000 fwmark 0x40000000/0x40000000 lookup main
nft delete table inet zapret_discord 2>/dev/null || true
nft -f - <<'EOF'
table inet zapret_discord {{
    chain postrouting {{
        type filter hook postrouting priority 300; policy accept;
        oifname != "{iface}" return
        meta mark & 0x40000000 != 0 return
        ip daddr {{ {excl_str} }} return
        tcp dport {{ 80, 443, 2053, 2083, 2087, 2096, 8443 }} ct original packets 1-12 counter queue num {QNUM} bypass
        udp dport {{ 443, 3478, 19294-19344, 50000-65535 }} ct original packets 1-12 counter queue num {QNUM} bypass
    }}
}}
EOF
"""
    nft_down = """#!/usr/bin/env bash
nft delete table inet zapret_discord 2>/dev/null || true
ip rule del pref 8000 fwmark 0x40000000/0x40000000 lookup main 2>/dev/null || true
"""
    with open(f"{OPT}/nft-up.sh", "w") as f:
        f.write(nft_up)
    with open(f"{OPT}/nft-down.sh", "w") as f:
        f.write(nft_down)
    os.chmod(f"{OPT}/nft-up.sh", 0o755)
    os.chmod(f"{OPT}/nft-down.sh", 0o755)


def build_strategies():
    B = f"{OPT}/bin"
    L = f"{OPT}/lists"
    discord_bin = f"{B}/ACTIVE_DISCORD_UDP.bin" if os.path.exists(f"{B}/ACTIVE_DISCORD_UDP.bin") else f"{B}/stun.bin"
    max_bin = f"{B}/tls_clienthello_max_ru.bin" if os.path.exists(f"{B}/tls_clienthello_max_ru.bin") else f"{B}/tls_clienthello_vk_com.bin"
    pda_bin = f"{B}/tls_clienthello_4pda_to.bin" if os.path.exists(f"{B}/tls_clienthello_4pda_to.bin") else f"{B}/tls_clienthello_www_google_com.bin"
    ggl_bin = f"{B}/tls_clienthello_www_google_com.bin"
    quic_bin = f"{B}/quic_initial_www_google_com.bin"
    stun_bin = f"{B}/stun.bin"

    def make(tcp_media, tcp_google, tcp_general, quic_repeats=6):
        return [
            f"--qnum={QNUM}",
            "--bind-fix4",
            "--dpi-desync-fwmark=0x40000000",
            "--filter-udp=443",
            f"--hostlist={L}/list-general.txt",
            f"--hostlist-exclude={L}/list-exclude.txt",
            "--dpi-desync=fake",
            f"--dpi-desync-repeats={quic_repeats}",
            f"--dpi-desync-fake-quic={quic_bin}",
            "--new",
            "--filter-udp=3478,19294-19344,50000-65535",
            "--filter-l7=discord,stun",
            "--dpi-desync=fake",
            f"--dpi-desync-fake-discord={discord_bin}",
            f"--dpi-desync-fake-stun={discord_bin}",
            "--dpi-desync-repeats=6",
            "--new",
            "--filter-tcp=2053,2083,2087,2096,8443",
            "--hostlist-domains=discord.media",
            *tcp_media,
            "--new",
            "--filter-tcp=443",
            f"--hostlist={L}/list-google.txt",
            "--ip-id=zero",
            *tcp_google,
            "--new",
            "--filter-tcp=80,443",
            f"--hostlist={L}/list-general.txt",
            f"--hostlist-exclude={L}/list-exclude.txt",
            *tcp_general,
        ]

    return [
        ("ALT4 (fake+multisplit badseq=1000)", make(
            ["--dpi-desync=fake,multisplit", "--dpi-desync-repeats=6", "--dpi-desync-fooling=badseq", "--dpi-desync-badseq-increment=1000", f"--dpi-desync-fake-tls={ggl_bin}"],
            ["--dpi-desync=fake,multisplit", "--dpi-desync-repeats=6", "--dpi-desync-fooling=badseq", "--dpi-desync-badseq-increment=1000", f"--dpi-desync-fake-tls={ggl_bin}"],
            ["--dpi-desync=fake,multisplit", "--dpi-desync-repeats=6", "--dpi-desync-fooling=badseq", "--dpi-desync-badseq-increment=1000", f"--dpi-desync-fake-tls={stun_bin}", f"--dpi-desync-fake-tls={ggl_bin}", f"--dpi-desync-fake-http={max_bin}"],
        )),
        ("ALT6 (multisplit seqovl=681 google)", make(
            ["--dpi-desync=multisplit", "--dpi-desync-split-seqovl=681", "--dpi-desync-split-pos=1", f"--dpi-desync-split-seqovl-pattern={ggl_bin}"],
            ["--dpi-desync=multisplit", "--dpi-desync-split-seqovl=681", "--dpi-desync-split-pos=1", f"--dpi-desync-split-seqovl-pattern={ggl_bin}"],
            ["--dpi-desync=multisplit", "--dpi-desync-split-seqovl=681", "--dpi-desync-split-pos=1", f"--dpi-desync-split-seqovl-pattern={ggl_bin}"],
        )),
        ("general (multisplit seqovl=568 4pda)", make(
            ["--dpi-desync=multisplit", "--dpi-desync-split-seqovl=681", "--dpi-desync-split-pos=1", f"--dpi-desync-split-seqovl-pattern={ggl_bin}"],
            ["--dpi-desync=multisplit", "--dpi-desync-split-seqovl=681", "--dpi-desync-split-pos=1", f"--dpi-desync-split-seqovl-pattern={ggl_bin}"],
            ["--dpi-desync=multisplit", "--dpi-desync-split-seqovl=568", "--dpi-desync-split-pos=1", f"--dpi-desync-split-seqovl-pattern={pda_bin}"],
        )),
        ("ALT2 (multisplit seqovl=652 pos=2)", make(
            ["--dpi-desync=multisplit", "--dpi-desync-split-seqovl=652", "--dpi-desync-split-pos=2", f"--dpi-desync-split-seqovl-pattern={ggl_bin}"],
            ["--dpi-desync=multisplit", "--dpi-desync-split-seqovl=652", "--dpi-desync-split-pos=2", f"--dpi-desync-split-seqovl-pattern={ggl_bin}"],
            ["--dpi-desync=multisplit", "--dpi-desync-split-seqovl=652", "--dpi-desync-split-pos=2", f"--dpi-desync-split-seqovl-pattern={ggl_bin}"],
        )),
        ("FAKE TLS AUTO (fake+multidisorder badseq)", make(
            ["--dpi-desync=fake,multidisorder", "--dpi-desync-split-pos=1,midsld", "--dpi-desync-repeats=11", "--dpi-desync-fooling=badseq", "--dpi-desync-fake-tls=0x00000000", "--dpi-desync-fake-tls=!", "--dpi-desync-fake-tls-mod=rnd,dupsid,sni=www.google.com"],
            ["--dpi-desync=fake,multidisorder", "--dpi-desync-split-pos=1,midsld", "--dpi-desync-repeats=11", "--dpi-desync-fooling=badseq", "--dpi-desync-fake-tls=0x00000000", "--dpi-desync-fake-tls=!", "--dpi-desync-fake-tls-mod=rnd,dupsid,sni=www.google.com"],
            ["--dpi-desync=fake,multidisorder", "--dpi-desync-split-pos=1,midsld", "--dpi-desync-repeats=11", "--dpi-desync-fooling=badseq", "--dpi-desync-fake-tls=0x00000000", "--dpi-desync-fake-tls=!", "--dpi-desync-fake-tls-mod=rnd,dupsid,sni=www.google.com", f"--dpi-desync-fake-http={max_bin}"],
            quic_repeats=11,
        )),
        ("ALT (fake+fakedsplit ts)", make(
            ["--dpi-desync=fake,fakedsplit", "--dpi-desync-repeats=6", "--dpi-desync-fooling=ts", "--dpi-desync-fakedsplit-pattern=0x00", f"--dpi-desync-fake-tls={ggl_bin}"],
            ["--dpi-desync=fake,fakedsplit", "--dpi-desync-repeats=6", "--dpi-desync-fooling=ts", "--dpi-desync-fakedsplit-pattern=0x00", f"--dpi-desync-fake-tls={ggl_bin}"],
            ["--dpi-desync=fake,fakedsplit", "--dpi-desync-repeats=6", "--dpi-desync-fooling=ts", "--dpi-desync-fakedsplit-pattern=0x00", f"--dpi-desync-fake-tls={stun_bin}", f"--dpi-desync-fake-tls={ggl_bin}", f"--dpi-desync-fake-http={max_bin}"],
        )),
        ("SIMPLE FAKE (hostfakesplit + fake ts)", make(
            ["--dpi-desync=fake", "--dpi-desync-repeats=6", "--dpi-desync-fooling=ts", f"--dpi-desync-fake-tls={ggl_bin}"],
            ["--dpi-desync=hostfakesplit", "--dpi-desync-fooling=ts", "--dpi-desync-hostfakesplit-mod=host=www.google.com"],
            ["--dpi-desync=fake", "--dpi-desync-repeats=6", "--dpi-desync-fooling=ts", f"--dpi-desync-fake-tls={ggl_bin}", f"--dpi-desync-fake-http={max_bin}"],
        )),
        ("MULTIDISORDER (1,midsld + fake ttl=4)", make(
            ["--dpi-desync=fake,multidisorder", "--dpi-desync-split-pos=1,midsld", "--dpi-desync-ttl=4", f"--dpi-desync-fake-tls={ggl_bin}"],
            ["--dpi-desync=fake,multidisorder", "--dpi-desync-split-pos=1,midsld", "--dpi-desync-ttl=4", f"--dpi-desync-fake-tls={ggl_bin}"],
            ["--dpi-desync=fake,multidisorder", "--dpi-desync-split-pos=1,midsld", "--dpi-desync-ttl=4", f"--dpi-desync-fake-tls={ggl_bin}"],
        )),
        ("SPLIT2+BADSEQ (1,midsld badseq=-10000)", make(
            ["--dpi-desync=fake,split2", "--dpi-desync-split-pos=1,midsld", "--dpi-desync-fooling=badseq", f"--dpi-desync-fake-tls={ggl_bin}"],
            ["--dpi-desync=fake,split2", "--dpi-desync-split-pos=1,midsld", "--dpi-desync-fooling=badseq", f"--dpi-desync-fake-tls={ggl_bin}"],
            ["--dpi-desync=fake,split2", "--dpi-desync-split-pos=1,midsld", "--dpi-desync-fooling=badseq", f"--dpi-desync-fake-tls={ggl_bin}"],
        )),
        ("DISORDER2+MD5SIG (midsld md5sig)", make(
            ["--dpi-desync=fake,disorder2", "--dpi-desync-split-pos=midsld", "--dpi-desync-fooling=md5sig", f"--dpi-desync-fake-tls={ggl_bin}"],
            ["--dpi-desync=fake,disorder2", "--dpi-desync-split-pos=midsld", "--dpi-desync-fooling=md5sig", f"--dpi-desync-fake-tls={ggl_bin}"],
            ["--dpi-desync=fake,disorder2", "--dpi-desync-split-pos=midsld", "--dpi-desync-fooling=md5sig", f"--dpi-desync-fake-tls={ggl_bin}"],
        )),
    ]


def probe_url(iface, url, ok_codes):
    r = subprocess.run(
        ["curl", "-4", "-sS", "--interface", iface, "--connect-timeout", "3", "--max-time", "4",
         "-o", "/dev/null", "-w", "%{http_code} %{time_total}", url],
        text=True, capture_output=True
    )
    parts = r.stdout.strip().split()
    code = parts[0] if parts else "000"
    tm = parts[1] if len(parts) > 1 else "?"
    return (code in ok_codes), code, tm


def patch_clash_config(cfg_path, yt_direct):
    try:
        import yaml
    except ImportError:
        print("[WARN] PyYAML не установлен — пропускаем автопатч Clash (установи python3-pyyaml или добавь DIRECT-правила вручную).")
        return False

    bak = cfg_path + ".bak_pre_zapret"
    if not os.path.exists(bak):
        shutil.copy2(cfg_path, bak)
        os.chmod(bak, 0o600)

    with open(cfg_path, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}

    rules = cfg.setdefault("rules", [])
    direct_rules = [
        "PROCESS-NAME,vesktop.bin,DIRECT",
        "PROCESS-NAME,Discord,DIRECT",
        "DOMAIN-SUFFIX,discord.com,DIRECT",
        "DOMAIN-SUFFIX,discord.gg,DIRECT",
        "DOMAIN-SUFFIX,discord.media,DIRECT",
        "DOMAIN-SUFFIX,discordapp.com,DIRECT",
        "DOMAIN-SUFFIX,discordapp.net,DIRECT",
        "DOMAIN-SUFFIX,discordcdn.com,DIRECT",
        "DOMAIN-SUFFIX,discord.co,DIRECT",
        "DOMAIN-SUFFIX,discordstatus.com,DIRECT",
        "DOMAIN-SUFFIX,dis.gd,DIRECT",
        "IP-CIDR,66.22.192.0/18,DIRECT,no-resolve",
        "IP-CIDR,162.159.128.0/20,DIRECT,no-resolve",
    ]
    if yt_direct:
        direct_rules += [
            "DOMAIN-SUFFIX,youtube.com,DIRECT",
            "DOMAIN-SUFFIX,googlevideo.com,DIRECT",
            "DOMAIN-SUFFIX,ytimg.com,DIRECT",
            "DOMAIN-SUFFIX,youtu.be,DIRECT",
            "DOMAIN-SUFFIX,yt3.ggpht.com,DIRECT",
            "DOMAIN-SUFFIX,youtubei.googleapis.com,DIRECT",
        ]

    drop_set = set(direct_rules)
    rules[:] = [r for r in rules if not (isinstance(r, str) and r in drop_set)]
    rules[:0] = direct_rules

    cand = cfg_path + ".new"
    with open(cand, "w", encoding="utf-8") as f:
        yaml.safe_dump(cfg, f, allow_unicode=True, sort_keys=False)
    os.chmod(cand, 0o600)

    mihomo = find_mihomo_bin()
    if mihomo:
        test = subprocess.run([mihomo, "-t", "-d", os.path.dirname(cfg_path), "-f", cand], text=True, capture_output=True)
        if test.returncode != 0:
            os.remove(cand)
            print("[FAIL] mihomo -t отклонил конфиг:", test.stdout, test.stderr, file=sys.stderr)
            return False

    os.replace(cand, cfg_path)
    os.chmod(cfg_path, 0o600)

    for svc in ("clash-verge-ai.service", "mihomo.service", "clash.service"):
        if sh(f"systemctl is-active {svc}", check=False).stdout.strip() == "active":
            sh(f"systemctl restart {svc}", check=False)
            time.sleep(2.0)
            break

    r_ds = subprocess.run(
        ["curl", "-4", "-sS", "--max-time", "5", "-o", "/dev/null", "-w", "%{http_code} %{time_total}s", "https://discord.com/api/v10/gateway"],
        text=True, capture_output=True
    )
    if not r_ds.stdout.startswith("200"):
        print(f"[WARN] Проверка Discord после патча Clash не прошла ({r_ds.stdout.strip()}), откатываем конфиг Clash!", file=sys.stderr)
        shutil.copy2(bak, cfg_path)
        os.chmod(cfg_path, 0o600)
        sh("systemctl restart clash-verge-ai.service 2>/dev/null || systemctl restart mihomo.service 2>/dev/null || true", check=False)
        return False

    print(f"[OK] Конфиг Clash ({cfg_path}) обновлён: Discord{' + YouTube' if yt_direct else ''} -> DIRECT (HTTP {r_ds.stdout.strip()})")
    return True


def main():
    parser = argparse.ArgumentParser(description="zapret (nfqws) installer for Discord & YouTube on Linux")
    parser.add_argument("--iface", help="Сетевой интерфейс выхода в интернет (по умолчанию автоопределение)")
    parser.add_argument("--clash-config", help="Путь к config.yaml для Clash/mihomo")
    parser.add_argument("--no-clash", action="store_true", help="Не трогать конфиг Clash/mihomo")
    parser.add_argument("--exclude-ips", default="", help="IP через запятую, которые исключить из zapret (например IP VPN)")
    parser.add_argument("--uninstall", "--rollback", dest="uninstall", action="store_true", help="Удалить zapret-discord и откатить Clash")
    args = parser.parse_args()

    if os.geteuid() != 0:
        print("Запусти с правами root: sudo python3 zapret_discord_setup.py", file=sys.stderr)
        sys.exit(1)

    clash_cfg = None if args.no_clash else find_clash_config(args.clash_config)
    if args.uninstall:
        uninstall(clash_cfg)
        return

    iface = args.iface or detect_uplink()
    arch = detect_arch()
    exclude_ips = {ip.strip() for ip in args.exclude_ips.split(",") if ip.strip()}
    exclude_ips |= extract_proxy_ips_from_clash(clash_cfg)

    print(f"[*] Интерфейс: {iface} | Архитектура: {arch}")
    if exclude_ips:
        print(f"[*] Исключены из zapret (VPN-сервера): {', '.join(sorted(exclude_ips))}")

    nfqws_dst = download_nfqws(arch)
    stage_assets()
    write_nft_scripts(iface, exclude_ips)

    sh(f"systemctl stop {ZAPRET_SVC}", check=False)
    sh("pkill -f '/opt/zapret-discord/nfqws'", check=False)
    sh(f"{OPT}/nft-up.sh")

    strategies = build_strategies()
    best_both = None
    best_discord = None

    print(f"[*] Автоподбор рабочей стратегии напрямую через {iface}...")
    for name, s_args in strategies:
        proc = subprocess.Popen([nfqws_dst, *s_args], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        time.sleep(0.35)
        if proc.poll() is not None:
            err = proc.stderr.read().strip()
            print(f"  [SKIP] {name}: {err.splitlines()[-1] if err else proc.returncode}")
            continue
        try:
            ds_ok, ds_code, ds_t = probe_url(iface, "https://discord.com/api/v10/gateway", {"200"})
            cdn_ok, cdn_code, cdn_t = probe_url(iface, "https://cdn.discordapp.com/", {"200", "301", "302", "403", "404"})
            yt_ok, yt_code, yt_t = probe_url(iface, "https://www.youtube.com/generate_204", {"204", "200"})
            print(f"  -> {name}: discord={ds_code}({ds_t}s) cdn={cdn_code}({cdn_t}s) yt={yt_code}({yt_t}s)")
            if ds_ok and cdn_ok and yt_ok:
                best_both = (name, s_args, True)
                break
            if ds_ok and cdn_ok and best_discord is None:
                best_discord = (name, s_args, False)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except Exception:
                proc.kill()

    winner = best_both or best_discord
    if not winner:
        print("\n[FAIL] Ни одна из 10 стратегий не пробила Discord на текущем провайдере.", file=sys.stderr)
        print(sh("nft list table inet zapret_discord", check=False).stdout)
        sh(f"{OPT}/nft-down.sh", check=False)
        sys.exit(1)

    win_name, win_args, yt_direct = winner
    print(f"\n[OK] Выбрана стратегия: {win_name} (YouTube напрямую={yt_direct})")

    run_sh = f"#!/usr/bin/env bash\nset -euo pipefail\nexec {nfqws_dst} " + " ".join(shlex.quote(a) for a in win_args) + "\n"
    with open(f"{OPT}/run-nfqws.sh", "w") as f:
        f.write(run_sh)
    os.chmod(f"{OPT}/run-nfqws.sh", 0o755)

    unit = f"""[Unit]
Description=Zapret nfqws DPI bypass for Discord & YouTube on {iface}
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
ExecStartPre={OPT}/nft-up.sh
ExecStart={OPT}/run-nfqws.sh
ExecStopPost={OPT}/nft-down.sh
Restart=on-failure
RestartSec=2
LimitNOFILE=65536

[Install]
WantedBy=multi-user.target
"""
    with open(f"/etc/systemd/system/{ZAPRET_SVC}", "w") as f:
        f.write(unit)
    sh("systemctl daemon-reload")
    sh(f"systemctl enable --now {ZAPRET_SVC}")
    time.sleep(0.5)
    if sh(f"systemctl is-active {ZAPRET_SVC}", check=False).stdout.strip() != "active":
        print("[FAIL] zapret-discord.service не запустился!", file=sys.stderr)
        sys.exit(1)

    # Enable TCP BBR
    sh("modprobe tcp_bbr", check=False)
    with open("/etc/modules-load.d/bbr.conf", "w") as f:
        f.write("tcp_bbr\n")
    with open("/etc/sysctl.d/99-bbr.conf", "w") as f:
        f.write("net.core.default_qdisc = fq\nnet.ipv4.tcp_congestion_control = bbr\n")
    sh("sysctl -p /etc/sysctl.d/99-bbr.conf", check=False)

    if clash_cfg:
        patch_clash_config(clash_cfg, yt_direct)

    print("\n========================================================")
    print(f"[SUCCESS] zapret-discord запущен ({win_name})!")
    print("  Статус:   systemctl status zapret-discord")
    print("  Откат:    sudo python3 /opt/zapret-discord/setup.py --uninstall")
    print("  Совет:    полностью перезапусти Discord / Vesktop после установки.")
    print("========================================================")


if __name__ == "__main__":
    main()
