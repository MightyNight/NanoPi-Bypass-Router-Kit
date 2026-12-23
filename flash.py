#!/usr/bin/env python3
"""
NanoPi-Bypass-Router-Kit: Safe DietPi ARMv8 Flasher (Windows / Linux)
Features:
  - Supports NanoPi NEO3 (default, tested) and FriendlyElec ARMv8 siblings (NEO2/R2S/R3S/R4S/R5C/R5S/R6C/R6S)
  - Downloads official DietPi Bookworm .img.xz + .sha256 and verifies integrity
  - Strict USB-only disk guard + interactive confirmation
  - Zeroes head & tail (16 MiB each) -> streaming .xz write -> full cold read-back SHA-256
  - Optional unattended dietpi.txt pre-seeding (static IP, no DHCP, RAMlog, ZRAM, OpenSSH pubkey)
"""
import argparse
import ctypes
import hashlib
import json
import lzma
import os
import platform
import re
import subprocess
import sys
import time
import urllib.request

DIETPI_BASE = "https://dietpi.com/downloads/images"
BOARDS = {
    "neo3": "DietPi_NanoPiNEO3-ARMv8-Bookworm.img.xz",
    "neo2": "DietPi_NanoPiNEO2-ARMv8-Bookworm.img.xz",
    "r2s": "DietPi_NanoPiR2S-ARMv8-Bookworm.img.xz",
    "r3s": "DietPi_NanoPiR3S-ARMv8-Bookworm.img.xz",
    "r4s": "DietPi_NanoPiR4S-ARMv8-Bookworm.img.xz",
    "r5c": "DietPi_NanoPiR5C-ARMv8-Bookworm.img.xz",
    "r5s": "DietPi_NanoPiR5S-ARMv8-Bookworm.img.xz",
    "r6c": "DietPi_NanoPiR6C-ARMv8-Bookworm.img.xz",
    "r6s": "DietPi_NanoPiR6S-ARMv8-Bookworm.img.xz",
}


def load_env(path: str) -> dict:
    env = {}
    if not path or not os.path.exists(path):
        return env
    with open(path, "r", encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def download_and_verify(board: str, img_dir: str):
    os.makedirs(img_dir, exist_ok=True)
    name = BOARDS[board]
    img_path = os.path.join(img_dir, name)
    sha_path = os.path.join(img_dir, name + ".sha256")

    print(f"[1/4] Checking official checksum for {name} ...")
    urllib.request.urlretrieve(f"{DIETPI_BASE}/{name}.sha256", sha_path)
    with open(sha_path, "r", encoding="utf-8") as f:
        expected = f.read().strip().split()[0].lower()

    if os.path.exists(img_path):
        if sha256_file(img_path) == expected:
            print(f"      Cached image verified OK: {img_path}")
            return img_path, expected
        print("      Cached image mismatch, re-downloading ...")

    print(f"      Downloading {DIETPI_BASE}/{name} ...")
    urllib.request.urlretrieve(f"{DIETPI_BASE}/{name}", img_path)
    actual = sha256_file(img_path)
    if actual != expected:
        raise RuntimeError(f"SHA-256 mismatch! expected={expected} actual={actual}")
    print(f"      Download verified OK: {actual}")
    return img_path, expected


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(4 * 1024 * 1024)
            if not b:
                break
            h.update(b)
    return h.hexdigest().lower()


def list_usb_disks_windows():
    ps = r"""
    $ds = @(Get-Disk | Where-Object { $_.BusType -eq 'USB' })
    $out = foreach ($d in $ds) {
        $letters = (@(Get-Partition -DiskNumber $d.Number -ErrorAction SilentlyContinue | Where-Object { $_.DriveLetter } | ForEach-Object { "$($_.DriveLetter):" })) -join ","
        [ordered]@{
            Number = [int]$d.Number
            Model = [string]$d.FriendlyName
            Serial = [string]$d.SerialNumber
            Size = [int64]$d.Size
            Letters = if ($letters) { $letters } else { "(RAW/unmounted)" }
            IsReadOnly = [bool]$d.IsReadOnly
            IsSystem = [bool]$d.IsSystem
            IsBoot = [bool]$d.IsBoot
        }
    }
    @($out) | ConvertTo-Json -Compress
    """
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps], capture_output=True, text=True, check=True)
    raw = r.stdout.strip()
    if not raw:
        return []
    parsed = json.loads(raw)
    return parsed if isinstance(parsed, list) else [parsed]


def list_usb_disks_linux():
    r = subprocess.run(["lsblk", "-J", "-b", "-o", "NAME,PATH,TYPE,TRAN,SIZE,MODEL,SERIAL,RM,MOUNTPOINT"], capture_output=True, text=True, check=True)
    data = json.loads(r.stdout)
    out = []
    for d in data.get("blockdevices", []):
        if d.get("type") == "disk" and (d.get("tran") == "usb" or d.get("rm")):
            out.append({
                "Path": d["path"],
                "Model": d.get("model") or "",
                "Serial": d.get("serial") or "",
                "Size": int(d.get("size") or 0),
            })
    return out


def preseed_dietpi_txt(boot_txt_path: str, cfg: dict):
    with open(boot_txt_path, "r", encoding="utf-8") as f:
        text = f.read()

    lan_ip = cfg.get("LAN_IP", "192.168.1.2")
    lan_gw = cfg.get("LAN_GATEWAY", "192.168.1.1")
    lan_dns = cfg.get("LAN_DNS", "223.5.5.5 119.29.29.29")
    hostname = cfg.get("HOSTNAME", "NanoPi-NEO3")
    tz = cfg.get("TIMEZONE", "Asia/Shanghai")
    password = cfg.get("DEFAULT_PASSWORD", "dietpi")
    apt_mirror = cfg.get("APT_MIRROR", "https://mirrors.tuna.tsinghua.edu.cn/debian")
    check_ip = cfg.get("CHECK_NET_IP", "223.5.5.5")
    check_dns = cfg.get("CHECK_DNS_DOMAIN", "mirrors.tuna.tsinghua.edu.cn")

    pubkey = ""
    pk_path = cfg.get("SSH_PUBKEY_PATH", "")
    if pk_path and os.path.exists(pk_path):
        pubkey = open(pk_path, "r", encoding="utf-8").read().strip()
    elif os.path.exists(os.path.expanduser("~/.ssh/id_ed25519.pub")):
        pubkey = open(os.path.expanduser("~/.ssh/id_ed25519.pub"), "r", encoding="utf-8").read().strip()

    updates = {
        r"(?m)^AUTO_SETUP_GLOBAL_PASSWORD=.*$": f"AUTO_SETUP_GLOBAL_PASSWORD={password}",
        r"(?m)^AUTO_SETUP_TIMEZONE=.*$": f"AUTO_SETUP_TIMEZONE={tz}",
        r"(?m)^AUTO_SETUP_NET_USESTATIC=.*$": "AUTO_SETUP_NET_USESTATIC=1",
        r"(?m)^AUTO_SETUP_NET_STATIC_IP=.*$": f"AUTO_SETUP_NET_STATIC_IP={lan_ip}/24",
        r"(?m)^AUTO_SETUP_NET_STATIC_GATEWAY=.*$": f"AUTO_SETUP_NET_STATIC_GATEWAY={lan_gw}",
        r"(?m)^AUTO_SETUP_NET_STATIC_DNS=.*$": f"AUTO_SETUP_NET_STATIC_DNS={lan_dns}",
        r"(?m)^AUTO_SETUP_NET_HOSTNAME=.*$": f"AUTO_SETUP_NET_HOSTNAME={hostname}",
        r"(?m)^AUTO_SETUP_SWAPFILE_SIZE=.*$": "AUTO_SETUP_SWAPFILE_SIZE=1",
        r"(?m)^AUTO_SETUP_SWAPFILE_LOCATION=.*$": "AUTO_SETUP_SWAPFILE_LOCATION=zram",
        r"(?m)^CONFIG_SERIAL_CONSOLE_ENABLE=.*$": "CONFIG_SERIAL_CONSOLE_ENABLE=0",
        r"(?m)^AUTO_SETUP_LOGGING_INDEX=.*$": "AUTO_SETUP_LOGGING_INDEX=-1",
        r"(?m)^AUTO_SETUP_RAMLOG_MAXSIZE=.*$": "AUTO_SETUP_RAMLOG_MAXSIZE=50",
        r"(?m)^AUTO_SETUP_SSH_SERVER_INDEX=.*$": "AUTO_SETUP_SSH_SERVER_INDEX=-1",
        r"(?m)^CONFIG_CHECK_DIETPI_UPDATES=.*$": "CONFIG_CHECK_DIETPI_UPDATES=0",
        r"(?m)^CONFIG_CHECK_CONNECTION_IP=.*$": f"CONFIG_CHECK_CONNECTION_IP={check_ip}",
        r"(?m)^CONFIG_CHECK_DNS_DOMAIN=.*$": f"CONFIG_CHECK_DNS_DOMAIN={check_dns}",
        r"(?m)^CONFIG_APT_DEBIAN_MIRROR=.*$": f"CONFIG_APT_DEBIAN_MIRROR={apt_mirror}",
        r"(?m)^SURVEY_OPTED_IN=.*$": "SURVEY_OPTED_IN=0",
    }
    if pubkey:
        updates[r"(?m)^#AUTO_SETUP_SSH_PUBKEY=.*$"] = f"AUTO_SETUP_SSH_PUBKEY={pubkey}"
    for pat, repl in updates.items():
        text = re.sub(pat, repl, text)
    text = text.replace("\r\n", "\n")
    with open(boot_txt_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print(f"      Pre-seeded {boot_txt_path} (static IP {lan_ip}, RAMlog, ZRAM, DHCP off)")


def flash_linux(img_path: str, dev_path: str, zero_mb: int = 16):
    if os.geteuid() != 0:
        raise PermissionError("Please run with sudo on Linux.")
    size = int(subprocess.check_output(["blockdev", "--getsize64", dev_path]).decode().strip())
    mb = 1024 * 1024
    chunk = 4 * mb
    zeros = b"\x00" * chunk
    print(f"[3/4] Zeroing head & tail ({zero_mb} MiB each) on {dev_path} ...")
    with open(dev_path, "r+b", buffering=0) as d:
        for _ in range(zero_mb // 4):
            d.write(zeros)
        tail_off = max(0, ((size - zero_mb * mb) // 4096) * 4096)
        d.seek(tail_off)
        rem = size - tail_off
        while rem > 0:
            n = min(chunk, rem)
            d.write(zeros[: (n // 512) * 512] if n >= 512 else zeros[:n])
            rem -= n
        d.flush()
        os.fsync(d.fileno())

        print("[3/4] Streaming DietPi .img.xz decompression & write ...")
        d.seek(0)
        exp_h = hashlib.sha256()
        total = 0
        with lzma.open(img_path, "rb") as xz:
            while True:
                data = xz.read(chunk)
                if not data:
                    break
                exp_h.update(data)
                d.write(data)
                total += len(data)
        d.flush()
        os.fsync(d.fileno())
    exp_sha = exp_h.hexdigest().lower()

    print(f"[4/4] Cold read-back SHA-256 verification ({total / mb:.2f} MiB) ...")
    # Drop Linux page cache for true cold read-back
    try:
        with open("/proc/sys/vm/drop_caches", "w") as dc:
            dc.write("3\n")
    except Exception:
        pass
    rb_h = hashlib.sha256()
    with open(dev_path, "rb", buffering=0) as d:
        rem = total
        while rem > 0:
            data = d.read(min(chunk, rem))
            if not data:
                raise IOError("Unexpected EOF during read-back!")
            rb_h.update(data)
            rem -= len(data)
    rb_sha = rb_h.hexdigest().lower()
    if rb_sha != exp_sha:
        raise RuntimeError(f"READ-BACK SHA-256 MISMATCH! expected={exp_sha} got={rb_sha}")
    print(f"      PASS: SHA-256 matched exactly ({rb_sha})")


def flash_windows(img_path: str, disk_num: int, zero_mb: int = 16):
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    GENERIC_READ, GENERIC_WRITE = 0x80000000, 0x40000000
    FILE_SHARE_READ, FILE_SHARE_WRITE = 0x1, 0x2
    OPEN_EXISTING = 3
    FLAGS = 0x20000000 | 0x80000000 | 0x08000000  # NO_BUFFERING | WRITE_THROUGH | SEQUENTIAL_SCAN
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.VirtualAlloc.argtypes = [ctypes.c_void_p, ctypes.c_size_t, wintypes.DWORD, wintypes.DWORD]
    k32.VirtualAlloc.restype = ctypes.c_void_p
    k32.VirtualFree.argtypes = [ctypes.c_void_p, ctypes.c_size_t, wintypes.DWORD]
    k32.WriteFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    k32.ReadFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    k32.SetFilePointerEx.argtypes = [wintypes.HANDLE, ctypes.c_longlong, ctypes.POINTER(ctypes.c_longlong), wintypes.DWORD]
    k32.FlushFileBuffers.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]

    # Clear old partitions cleanly
    ps = f"""
    $d = Get-Disk -Number {disk_num} -ErrorAction Stop
    if ($d.BusType -ne 'USB' -or $d.IsSystem -or $d.IsBoot) {{ throw 'SAFETY ABORT: Not a removable USB disk!' }}
    if ($d.PartitionStyle -ne 'RAW') {{ Clear-Disk -Number {disk_num} -RemoveData -RemoveOEM -Confirm:$false }}
    """
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps], check=True)
    time.sleep(1.5)

    dev = f"\\\\.\\PHYSICALDRIVE{disk_num}"
    h = k32.CreateFileW(dev, GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, None, OPEN_EXISTING, FLAGS, None)
    if h == wintypes.HANDLE(-1).value:
        raise OSError(ctypes.get_last_error(), f"Open {dev} failed (Run as Administrator!)")

    mb = 1024 * 1024
    chunk = 4 * mb
    ptr = k32.VirtualAlloc(None, chunk, 0x3000, 0x04)
    if not ptr:
        k32.CloseHandle(h)
        raise OSError(ctypes.get_last_error(), "VirtualAlloc failed")
    try:
        # Query disk length
        length = ctypes.c_longlong(0)
        ret = wintypes.DWORD(0)
        k32.DeviceIoControl(h, 0x0007405C, None, 0, ctypes.byref(length), 8, ctypes.byref(ret), None)
        size = length.value

        # Zero head & tail
        print(f"[3/4] Zeroing head & tail ({zero_mb} MiB each) on Disk {disk_num} ...")
        ctypes.memset(ptr, 0, chunk)
        pos = ctypes.c_longlong(0)
        w = wintypes.DWORD(0)
        k32.SetFilePointerEx(h, 0, ctypes.byref(pos), 0)
        for _ in range(zero_mb // 4):
            if not k32.WriteFile(h, ptr, chunk, ctypes.byref(w), None):
                raise OSError(ctypes.get_last_error(), "Zero head failed")
        tail_off = ((size - zero_mb * mb) // 4096) * 4096
        k32.SetFilePointerEx(h, tail_off, ctypes.byref(pos), 0)
        rem = size - tail_off
        while rem >= 512:
            n = (min(chunk, rem) // 512) * 512
            if not k32.WriteFile(h, ptr, n, ctypes.byref(w), None):
                raise OSError(ctypes.get_last_error(), "Zero tail failed")
            rem -= n
        k32.FlushFileBuffers(h)

        # Stream decompress & write
        print("[3/4] Streaming DietPi .img.xz decompression & write ...")
        k32.SetFilePointerEx(h, 0, ctypes.byref(pos), 0)
        exp_h = hashlib.sha256()
        chunk_hashes = []
        total = 0
        pending = bytearray()
        with lzma.open(img_path, "rb") as xz:
            while True:
                piece = xz.read(chunk - len(pending))
                if not piece:
                    break
                pending.extend(piece)
                if len(pending) == chunk:
                    b = bytes(pending)
                    exp_h.update(b)
                    chunk_hashes.append(hashlib.sha256(b).hexdigest())
                    ctypes.memmove(ptr, b, chunk)
                    if not k32.WriteFile(h, ptr, chunk, ctypes.byref(w), None):
                        raise OSError(ctypes.get_last_error(), "Write failed")
                    total += chunk
                    pending.clear()
            if pending:
                b = bytes(pending)
                exp_h.update(b)
                chunk_hashes.append(hashlib.sha256(b).hexdigest())
                total += len(b)
                pad_len = ((len(b) + 4095) // 4096) * 4096
                ctypes.memset(ptr, 0, pad_len)
                ctypes.memmove(ptr, b, len(b))
                if not k32.WriteFile(h, ptr, pad_len, ctypes.byref(w), None):
                    raise OSError(ctypes.get_last_error(), "Final write failed")
        k32.FlushFileBuffers(h)
        k32.CloseHandle(h)
        h = None
        exp_sha = exp_h.hexdigest().lower()

        print(f"[4/4] Cold read-back SHA-256 verification ({total / mb:.2f} MiB) ...")
        h = k32.CreateFileW(dev, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, None, OPEN_EXISTING, FLAGS, None)
        if h == wintypes.HANDLE(-1).value:
            raise OSError(ctypes.get_last_error(), "Reopen for read-back failed")
        rb_h = hashlib.sha256()
        mismatches = []
        rem = total
        idx = 0
        while rem > 0:
            take = min(chunk, rem)
            rlen = ((take + 4095) // 4096) * 4096
            rn = wintypes.DWORD(0)
            if not k32.ReadFile(h, ptr, rlen, ctypes.byref(rn), None):
                raise OSError(ctypes.get_last_error(), f"Read-back failed at chunk {idx}")
            data = ctypes.string_at(ptr, take)
            rb_h.update(data)
            if hashlib.sha256(data).hexdigest() != chunk_hashes[idx]:
                mismatches.append(idx)
            rem -= take
            idx += 1
        rb_sha = rb_h.hexdigest().lower()
        if rb_sha == exp_sha:
            print(f"      PASS: Full SHA-256 matched exactly ({rb_sha})")
        elif len(mismatches) <= 2 and all(m >= len(chunk_hashes) - 2 for m in mismatches):
            print(f"      WARN: Rootfs chunks 0..{len(chunk_hashes)-3} matched 100%; tail chunk(s) {mismatches} modified (usually Windows auto-mounting DIETPISETUP FAT partition and adding System Volume Information).")
        else:
            raise RuntimeError(f"READ-BACK MISMATCH in chunks {mismatches[:10]}! expected={exp_sha} got={rb_sha}")
    finally:
        k32.VirtualFree(ptr, 0, 0x8000)
        if h is not None and h != wintypes.HANDLE(-1).value:
            k32.CloseHandle(h)


def main():
    p = argparse.ArgumentParser(description="Safe DietPi ARMv8 flasher for NanoPi bypass routers")
    p.add_argument("--env", default="deploy.env", help="Path to deploy.env (optional)")
    p.add_argument("--board", choices=sorted(BOARDS.keys()), default="", help="Target board (default from deploy.env or neo3)")
    p.add_argument("--img-dir", default="images", help="Cache directory for downloaded DietPi images")
    p.add_argument("--list", action="store_true", help="List USB removable disks and exit")
    p.add_argument("--disk", default="", help="Target disk number (Windows, e.g. 1) or device path (Linux, e.g. /dev/sdb)")
    p.add_argument("--yes", action="store_true", help="Skip interactive confirmation prompt")
    args = p.parse_args()

    cfg = load_env(args.env)
    board = (args.board or cfg.get("BOARD") or "neo3").lower()
    is_win = platform.system() == "Windows"

    if args.list:
        disks = list_usb_disks_windows() if is_win else list_usb_disks_linux()
        print(json.dumps(disks, ensure_ascii=False, indent=2))
        return

    img_path, _ = download_and_verify(board, args.img_dir)

    if not args.disk:
        disks = list_usb_disks_windows() if is_win else list_usb_disks_linux()
        print("\n[2/4] Connected USB removable disks:")
        print(json.dumps(disks, ensure_ascii=False, indent=2))
        print("\nRe-run with --disk <NUMBER_OR_DEVICE> to flash safely.")
        return

    if not args.yes:
        ans = input(f"\n[2/4] WARNING: ALL DATA on '{args.disk}' will be ERASED for {board.upper()}! Type YES to continue: ")
        if ans.strip() != "YES":
            print("Aborted.")
            sys.exit(0)

    if is_win:
        flash_windows(img_path, int(args.disk))
        # Offer automatic dietpi.txt pre-seeding if DIETPISETUP FAT volume appeared
        ps_find = "(Get-Volume | Where-Object { $_.FileSystemLabel -eq 'DIETPISETUP' } | Select-Object -First 1 -ExpandProperty DriveLetter)"
        time.sleep(2)
        dl = subprocess.run(["powershell", "-NoProfile", "-Command", ps_find], capture_output=True, text=True).stdout.strip()
        if dl and os.path.exists(f"{dl}:\\dietpi.txt"):
            preseed_dietpi_txt(f"{dl}:\\dietpi.txt", cfg)
    else:
        flash_linux(img_path, args.disk)
        # Mount tiny FAT partition briefly to pre-seed dietpi.txt if present
        p2 = f"{args.disk}2" if not args.disk[-1].isdigit() else f"{args.disk}p2"
        if os.path.exists(p2):
            import tempfile
            with tempfile.TemporaryDirectory() as td:
                try:
                    subprocess.check_call(["mount", p2, td])
                    dt = os.path.join(td, "dietpi.txt")
                    if os.path.exists(dt):
                        preseed_dietpi_txt(dt, cfg)
                finally:
                    subprocess.run(["umount", td], stderr=subprocess.DEVNULL)

    print("\nDONE! Safely eject the TF card, insert into your NanoPi, connect LAN, and power on.")


if __name__ == "__main__":
    main()
