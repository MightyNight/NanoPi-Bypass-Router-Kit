#!/usr/bin/env python3
"""
Auto-refresh Mihomo subscription on NanoPi bypass router.
Probes real exit IP country of each node using an isolated loopback Mihomo instance
(zero downtime to live traffic), locks outbound exit strictly to EXIT_COUNTRY (or ALL),
validates with `mihomo -t`, hot-reloads via API, and rolls back automatically on failure.
Never prints subscription URLs, passwords, UUIDs, or server hostnames.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request

MIHOMO_BIN = "/usr/local/bin/mihomo"
MIHOMO_DIR = "/etc/mihomo"
KIT_ENV_FILE = "/etc/mihomo/kit.env"
SUB_URL_FILE = "/etc/mihomo/subscription.url"
LIVE_CONFIG = "/etc/mihomo/config.yaml"
PREV_CONFIG = "/etc/mihomo/config.yaml.prev"
TMPL_CONFIG = "/etc/mihomo/mihomo-config.yaml.tmpl"
STATE_DIR = "/var/lib/mihomo"
STATE_FILE = os.path.join(STATE_DIR, "last_sub_update.json")
LOCAL_PROXY = "http://127.0.0.1:7890"
LIVE_API = "http://127.0.0.1:9090"

PROBE_API_PORT = 19090
PROBE_MIXED_PORT = 17890


def log(msg: str):
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}", flush=True)


def load_env(path: str) -> dict:
    d = {}
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            for raw in f:
                s = raw.strip()
                if s and not s.startswith("#") and "=" in s:
                    k, v = s.split("=", 1)
                    d[k.strip()] = v.strip().strip('"').strip("'")
    return d


def save_state(obj: dict):
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def fetch_subscription(url: str) -> str:
    for label, p_args in [("direct", []), ("via_local_proxy", ["-x", LOCAL_PROXY])]:
        try:
            cmd = ["curl", "-fsSL", "--retry", "2", "--max-time", "25", "-A", "clash-verge/v2.0"] + p_args + [url]
            out = subprocess.check_output(cmd, stderr=subprocess.DEVNULL).decode("utf-8", errors="replace")
            if "proxies:" in out and len(out) > 100:
                log(f"Fetched subscription OK ({label}, {len(out)} bytes)")
                return out
        except Exception:
            log(f"Subscription fetch failed via {label}")
    raise RuntimeError("Failed to fetch valid Clash YAML subscription")


def probe_nodes(proxies_block: str, node_names: list):
    import yaml

    with tempfile.TemporaryDirectory(prefix="mihomo_probe_") as td:
        probe_cfg = os.path.join(td, "probe.yaml")
        groups_yaml = yaml.safe_dump(
            {"proxy-groups": [{"name": "PROBE", "type": "select", "proxies": node_names}]},
            allow_unicode=True,
            sort_keys=False,
        )
        content = (
            f"mixed-port: {PROBE_MIXED_PORT}\n"
            f"allow-lan: false\n"
            f"bind-address: 127.0.0.1\n"
            f"mode: rule\n"
            f"log-level: error\n"
            f"ipv6: false\n"
            f"routing-mark: 255\n"
            f"external-controller: 127.0.0.1:{PROBE_API_PORT}\n"
            f"secret: \"\"\n"
            f"find-process-mode: off\n"
            + proxies_block
            + "\n"
            + groups_yaml
            + "\nrules:\n  - MATCH,PROBE\n"
        )
        with open(probe_cfg, "w", encoding="utf-8") as f:
            f.write(content)

        proc = subprocess.Popen(
            [MIHOMO_BIN, "-d", td, "-f", probe_cfg],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            ready = False
            for _ in range(25):
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{PROBE_API_PORT}/version", timeout=1) as r:
                        if r.status == 200:
                            ready = True
                            break
                except Exception:
                    time.sleep(0.3)
            if not ready:
                raise RuntimeError("Isolated probe mihomo failed to start")

            results = []
            for idx, name in enumerate(node_names, 1):
                req = urllib.request.Request(
                    f"http://127.0.0.1:{PROBE_API_PORT}/proxies/PROBE",
                    data=json.dumps({"name": name}).encode(),
                    method="PUT",
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req, timeout=5):
                    pass
                time.sleep(0.2)

                delay_ms = None
                try:
                    durl = (
                        f"http://127.0.0.1:{PROBE_API_PORT}/proxies/"
                        f"{urllib.parse.quote(name, safe='')}/delay"
                        "?url=https://www.google.com/generate_204&timeout=5000"
                    )
                    with urllib.request.urlopen(durl, timeout=7) as r:
                        delay_ms = json.loads(r.read().decode()).get("delay")
                except Exception:
                    pass

                cc, city = "ERR", ""
                for url, kind in [
                    ("http://ip-api.com/json/?fields=status,countryCode,city", "ipapi"),
                    ("https://ipinfo.io/json", "ipinfo"),
                ]:
                    try:
                        raw = subprocess.check_output(
                            ["curl", "-sS", "--max-time", "8", "-x", f"http://127.0.0.1:{PROBE_MIXED_PORT}", url],
                            stderr=subprocess.DEVNULL,
                        ).decode().strip()
                        j = json.loads(raw)
                        if kind == "ipapi" and j.get("status") == "success":
                            cc, city = j.get("countryCode", "ERR"), j.get("city", "")
                            break
                        if kind == "ipinfo" and j.get("country"):
                            cc, city = j.get("country", "ERR"), j.get("city", "")
                            break
                    except Exception:
                        continue

                log(f"Probe node #{idx}: exit={cc} ({city}) delay={delay_ms}ms")
                results.append({"idx": idx, "name": name, "cc": cc, "city": city, "delay_ms": delay_ms})
            return results
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except Exception:
                proc.kill()


def reload_live_mihomo(cfg_path: str):
    try:
        req = urllib.request.Request(
            f"{LIVE_API}/configs?force=true",
            data=json.dumps({"path": cfg_path}).encode(),
            method="PUT",
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            if r.status in (200, 204):
                time.sleep(2)
                return
    except Exception as e:
        log(f"API hot-reload failed ({e}), restarting mihomo.service")
    subprocess.check_call(["systemctl", "restart", "mihomo.service"])
    time.sleep(5)


def verify_live_exit():
    for url, kind in [
        ("http://ip-api.com/json/?fields=status,countryCode,city", "ipapi"),
        ("https://ipinfo.io/json", "ipinfo"),
    ]:
        try:
            raw = subprocess.check_output(
                ["curl", "-sS", "--max-time", "10", "-x", LOCAL_PROXY, url],
                stderr=subprocess.DEVNULL,
            ).decode().strip()
            j = json.loads(raw)
            if kind == "ipapi" and j.get("status") == "success":
                return j.get("countryCode", "ERR"), j.get("city", "")
            if kind == "ipinfo" and j.get("country"):
                return j.get("country", "ERR"), j.get("city", "")
        except Exception:
            continue
    return "ERR", ""


def main():
    import yaml

    p = argparse.ArgumentParser(description="Refresh Mihomo subscription with optional real-IP country lock")
    p.add_argument("--country", default="", help="Target ISO country code (e.g. JP, US, SG) or ALL")
    p.add_argument("--lan-subnet", default="", help="LAN CIDR subnet (e.g. 192.168.1.0/24)")
    args = p.parse_args()

    env = load_env(KIT_ENV_FILE)
    target_cc = (args.country or env.get("EXIT_COUNTRY") or "ALL").upper()
    lan_subnet = args.lan_subnet or env.get("LAN_SUBNET") or "192.168.1.0/24"

    if not os.path.exists(SUB_URL_FILE):
        raise RuntimeError(f"Missing {SUB_URL_FILE}")
    sub_url = open(SUB_URL_FILE, "r", encoding="utf-8").read().strip()
    if not sub_url.startswith(("http://", "https://")):
        raise RuntimeError("Invalid subscription URL format")

    log(f"=== Subscription Refresh Start (target={target_cc}) ===")
    sub_yaml = fetch_subscription(sub_url)
    parsed = yaml.safe_load(sub_yaml)
    proxies_list = parsed.get("proxies", []) if isinstance(parsed, dict) else []
    node_names = [x["name"] for x in proxies_list if isinstance(x, dict) and x.get("name")]
    if not node_names:
        raise RuntimeError("Subscription contains no valid proxies")
    proxies_block = yaml.safe_dump({"proxies": proxies_list}, allow_unicode=True, sort_keys=False, default_flow_style=False)

    cc_summary = {}
    if target_cc == "ALL":
        selected_nodes = node_names
        log(f"Mode ALL: using all {len(selected_nodes)} nodes")
    else:
        probe = probe_nodes(proxies_block, node_names)
        for r in probe:
            cc_summary[r["cc"]] = cc_summary.get(r["cc"], 0) + 1
        selected_nodes = [r["name"] for r in probe if r["cc"] == target_cc]
        log(f"Country summary: {cc_summary} -> matched {len(selected_nodes)} {target_cc} node(s)")
        if not selected_nodes:
            msg = f"No verified {target_cc} nodes found; keeping previous config unchanged."
            log("WARNING: " + msg)
            save_state({
                "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                "status": f"kept_previous_no_{target_cc.lower()}",
                "target_country": target_cc,
                "total_nodes": len(node_names),
                "matched_count": 0,
                "countries": cc_summary,
            })
            return

    group_name = f"EXIT-{target_cc}" if target_cc != "ALL" else "PROXY"
    auto_name = f"{group_name}-Auto"
    groups_yaml = yaml.safe_dump(
        {
            "proxy-groups": [
                {"name": group_name, "type": "select", "proxies": [auto_name] + selected_nodes},
                {
                    "name": auto_name,
                    "type": "url-test",
                    "proxies": selected_nodes,
                    "url": "https://www.google.com/generate_204",
                    "interval": 300,
                    "tolerance": 50,
                },
            ]
        },
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
    )

    with open(TMPL_CONFIG, "r", encoding="utf-8") as f:
        tmpl = f.read().replace("__LAN_SUBNET__", lan_subnet)
    header = tmpl.split("\nproxies:", 1)[0].rstrip()
    rules = tmpl.split("\nrules:", 1)[1].replace("MATCH,PROXY", f"MATCH,{group_name}")
    new_cfg = f"{header}\n\n{proxies_block}\n{groups_yaml}\nrules:{rules}\n"

    tmp_cfg = LIVE_CONFIG + ".new"
    with open(tmp_cfg, "w", encoding="utf-8", newline="\n") as f:
        f.write(new_cfg)
    os.chmod(tmp_cfg, 0o600)

    log("Validating candidate config with mihomo -t ...")
    subprocess.check_call([MIHOMO_BIN, "-t", "-d", MIHOMO_DIR, "-f", tmp_cfg])

    if os.path.exists(LIVE_CONFIG):
        shutil.copy2(LIVE_CONFIG, PREV_CONFIG)
        os.chmod(PREV_CONFIG, 0o600)
    os.replace(tmp_cfg, LIVE_CONFIG)
    os.chmod(LIVE_CONFIG, 0o600)

    reload_live_mihomo(LIVE_CONFIG)
    live_cc, live_city = verify_live_exit()
    log(f"Live exit verified: {live_cc} ({live_city})")

    if target_cc != "ALL" and live_cc != target_cc:
        log(f"WARNING: Live exit {live_cc} != target {target_cc}, rolling back!")
        if os.path.exists(PREV_CONFIG):
            shutil.copy2(PREV_CONFIG, LIVE_CONFIG)
            os.chmod(LIVE_CONFIG, 0o600)
            reload_live_mihomo(LIVE_CONFIG)
        save_state({
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "status": "rolled_back",
            "target_country": target_cc,
            "live_exit": f"{live_cc} ({live_city})",
        })
        sys.exit(1)

    save_state({
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "status": "ok",
        "target_country": target_cc,
        "total_nodes": len(node_names),
        "matched_count": len(selected_nodes),
        "countries": cc_summary,
        "live_exit": f"{live_cc} ({live_city})",
    })
    log("=== Subscription Refresh SUCCESS ===")


if __name__ == "__main__":
    main()
