#!/usr/bin/env python3
"""
jiostb-rooted — 1-Click Jio Set-Top Box Root, Bootloader Unlock & Magisk Installer.
Supports JHSC200 & JHSD200 (franklin, Android 11 / JioOS 2.0).

Safety features:
  - Target listing & device guard (refuses phones / unknown devices by default)
  - Full stock partition backups (boot, env, dtbo, vbmeta, bootloader) + SHA-256
  - CRC32 verification before & after U-Boot env unlock
  - Mandatory cold power-cycle (pull the plug) prompt after bootloader unlock
  - Offline --dry-run and --self-test modes for safe verification
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime
import hashlib
import ipaddress
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import zipfile

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
LIB_DIR = os.path.join(ROOT_DIR, "lib")
BACKUPS_ROOT = os.path.join(ROOT_DIR, "backups")

SUPPORTED_MODELS = {
    "JHSC200": "Jio UHD Hybrid STB (franklin, Android 11)",
    "JHSD200": "Jio STB D200 v3 (franklin, Android 11)",
}

MAGISK_KIT_FILES = {
    "assets/boot_patch.sh": "boot_patch.sh",
    "assets/util_functions.sh": "util_functions.sh",
    "lib/armeabi-v7a/libbusybox.so": "busybox",
    "lib/armeabi-v7a/libmagiskboot.so": "magiskboot",
    "lib/armeabi-v7a/libmagiskinit.so": "magiskinit",
    "lib/armeabi-v7a/libmagisk.so": "magisk",
    "lib/armeabi-v7a/libinit-ld.so": "init-ld",
    "lib/armeabi-v7a/libmagiskpolicy.so": "magiskpolicy",
}


def banner(text: str) -> None:
    line = "=" * 62
    print(f"\n{line}\n  {text}\n{line}")


def info(msg: str) -> None:
    print(f"[*] {msg}")


def ok(msg: str) -> None:
    print(f"[+] {msg}")


def warn(msg: str) -> None:
    print(f"[!] {msg}")


def die(msg: str) -> None:
    print(f"[x] ERROR: {msg}", file=sys.stderr)
    sys.exit(1)


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def run(cmd: list[str], check: bool = True) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, text=True, capture_output=True, check=check)
    except subprocess.CalledProcessError as e:
        if e.stdout:
            print(e.stdout.strip())
        if e.stderr:
            print(f"[!] stderr: {e.stderr.strip()}")
        raise


def adb(serial: str, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return run(["adb", "-s", serial, *args], check=check)


def adb_shell(serial: str, script: str, check: bool = True) -> str:
    res = adb(serial, "shell", script, check=check)
    return res.stdout.strip()


def root_shell(serial: str, cmd: str, check: bool = True) -> str:
    safe_cmd = cmd.replace('"', '\\"')
    return adb_shell(serial, f'/data/local/tmp/root.sh "{safe_cmd}"', check=check)


def check_prerequisites() -> None:
    if not shutil.which("adb"):
        die("'adb' was not found in PATH. Install Android Platform-Tools and try again.")
    for req in ("Tr069Exec.jar", "envpatch.py", "Magisk-v31.1.apk"):
        p = os.path.join(LIB_DIR, req)
        if not os.path.isfile(p):
            die(f"Missing required file: {p}")


def get_local_subnet() -> str | None:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        local_ip = s.getsockname()[0]
        s.close()
        net = ipaddress.ip_network(f"{local_ip}/24", strict=False)
        return str(net)
    except Exception:
        return None


def probe_adb_port(ip: str, timeout: float = 0.35) -> str | None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            if s.connect_ex((ip, 5555)) == 0:
                return ip
    except Exception:
        pass
    return None


def scan_subnet_for_adb(cidr: str) -> list[str]:
    info(f"Scanning {cidr} for ADB (port 5555)...")
    net = ipaddress.ip_network(cidr, strict=False)
    hosts = [str(h) for h in net.hosts()]
    found: list[str] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=64) as ex:
        for res in ex.map(probe_adb_port, hosts):
            if res:
                found.append(res)
    return sorted(found)


def list_connected_devices() -> list[dict]:
    res = run(["adb", "devices", "-l"], check=False)
    devices = []
    for line in res.stdout.splitlines()[1:]:
        line = line.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        serial, state = parts[0], parts[1]
        if state != "device":
            devices.append({"serial": serial, "state": state, "model": "?", "device": "?", "supported": False})
            continue
        model = adb_shell(serial, "getprop ro.product.model", check=False)
        dev = adb_shell(serial, "getprop ro.product.device", check=False)
        build = adb_shell(serial, "getprop ro.build.display.id", check=False)
        crypto = adb_shell(serial, "getprop ro.crypto.state", check=False)
        vbmeta = adb_shell(serial, "getprop ro.boot.vbmeta.device_state", check=False)
        supported = model in SUPPORTED_MODELS and dev == "franklin"
        devices.append({
            "serial": serial,
            "state": state,
            "model": model,
            "device": dev,
            "build": build,
            "crypto": crypto,
            "vbmeta": vbmeta,
            "supported": supported,
        })
    return devices


def select_stb(target_arg: str | None = None) -> dict:
    if target_arg:
        if ":" in target_arg and not target_arg.startswith("emulator"):
            run(["adb", "connect", target_arg], check=False)
        elif target_arg.count(".") == 3:
            target_arg = f"{target_arg}:5555"
            run(["adb", "connect", target_arg], check=False)
        devs = [d for d in list_connected_devices() if d["serial"] == target_arg]
        if not devs or devs[0]["state"] != "device":
            die(f"Target {target_arg} is not online over ADB.")
        return devs[0]

    while True:
        banner("STEP 1: Discover & Select Your Jio Set-Top Box")
        devs = list_connected_devices()
        if devs:
            print("Connected ADB targets:")
            for idx, d in enumerate(devs, 1):
                tag = "SUPPORTED STB" if d["supported"] else ("OFFLINE" if d["state"] != "device" else "NOT A SUPPORTED JIO STB")
                extra = f"build={d.get('build','?')} lock={d.get('vbmeta','?')}" if d["state"] == "device" else d["state"]
                print(f"  [{idx}] {d['serial']:22s}  model={d['model']:10s}  device={d['device']:10s}  [{tag}] ({extra})")
        else:
            print("No ADB devices currently connected.")

        print("\nOptions:")
        if devs:
            print("  Enter number (1..N) to select a target")
        print("  [S] Scan local network for STBs (port 5555)")
        print("  [I] Connect manually by IP address")
        print("  [R] Refresh list")
        print("  [Q] Quit")

        choice = input("\nSelect option: ").strip()
        if choice.lower() == "q":
            sys.exit(0)
        if choice.lower() == "r":
            continue
        if choice.lower() == "s":
            cidr = get_local_subnet() or input("Enter subnet CIDR (e.g. 192.168.29.0/24): ").strip()
            ips = scan_subnet_for_adb(cidr)
            if not ips:
                warn("No hosts with open ADB port 5555 found.")
            for ip in ips:
                info(f"Connecting to {ip}:5555 ...")
                run(["adb", "connect", f"{ip}:5555"], check=False)
            continue
        if choice.lower() == "i":
            ip = input("Enter STB IP (e.g. 192.168.29.216): ").strip()
            if ip:
                target = ip if ":" in ip else f"{ip}:5555"
                run(["adb", "connect", target], check=False)
            continue
        if choice.isdigit() and 1 <= int(choice) <= len(devs):
            picked = devs[int(choice) - 1]
            if picked["state"] != "device":
                warn(f"Device {picked['serial']} is '{picked['state']}', not 'device'. Check TV ADB prompt.")
                continue
            if not picked["supported"]:
                warn(f"Target {picked['serial']} (model={picked['model']}, device={picked['device']}) is NOT in SUPPORTED_MODELS!")
                warn("Refusing to run STB root steps on a phone or unsupported device.")
                continue
            return picked


def verify_device_safety(dev: dict, dry_run: bool) -> None:
    serial = dev["serial"]
    banner("STEP 2: Pre-Flight Compatibility Check")
    abi = adb_shell(serial, "getprop ro.product.cpu.abi", check=False)
    crypto = dev.get("crypto", "")
    info(f"Target: {serial} | model={dev['model']} | device={dev['device']} | abi={abi} | crypto={crypto}")
    if "armeabi-v7a" not in abi and "arm" not in abi:
        die(f"Unexpected ABI '{abi}' (expected armeabi-v7a).")
    if crypto in ("file", "block"):
        warn(f"/data is encrypted (ro.crypto.state={crypto}). Unlocking bootloader can wipe /data!")
        if input("Type YES to continue anyway: ").strip() != "YES":
            die("Aborted by user.")
    if dry_run:
        ok("Dry-run: compatibility checks passed.")


def deploy_tr069_root(serial: str, dry_run: bool) -> None:
    banner("STEP 3: Deploy Temporary Root Shell (tr069native)")
    if dry_run:
        ok("Dry-run: would ensure insight.tr069.client is enabled, push Tr069Exec.jar + root.sh, verify uid=0.")
        return
    adb_shell(serial, "pm enable insight.tr069.client >/dev/null 2>&1 || true", check=False)
    adb(serial, "push", os.path.join(LIB_DIR, "Tr069Exec.jar"), "/data/local/tmp/Tr069Exec.jar")
    root_sh = "#!/system/bin/sh\nCLASSPATH=/data/local/tmp/Tr069Exec.jar exec /system/bin/app_process / Tr069Exec exec 14 \"$1\"\n"
    adb_shell(serial, f"cat <<'EOF' > /data/local/tmp/root.sh\n{root_sh}EOF\nchmod 755 /data/local/tmp/root.sh")
    out = root_shell(serial, "id", check=False)
    if "uid=0" not in out:
        die(f"tr069native root failed (got '{out}'). Ensure insight.tr069.client is running.")
    ok(f"Temporary root shell active: {out}")


def get_partition_geometry(serial: str, part: str) -> tuple[int, int]:
    start_raw = root_shell(serial, f"cat /sys/class/block/{part}/start")
    size_raw = root_shell(serial, f"cat /sys/class/block/{part}/size")
    start_digits = "".join(c for c in start_raw if c.isdigit())
    size_digits = "".join(c for c in size_raw if c.isdigit())
    if not start_digits or not size_digits:
        die(f"Cannot read sector geometry for partition '{part}' (start='{start_raw}', size='{size_raw}').")
    return int(start_digits), int(size_digits)


def backup_partitions(serial: str, backup_dir: str, dry_run: bool) -> tuple[str, str]:
    banner("STEP 4: Backup Stock Partitions (boot, env, dtbo, vbmeta, bootloader)")
    os.makedirs(backup_dir, exist_ok=True)
    parts = ["boot", "env", "dtbo", "vbmeta", "bootloader"]
    sums = []
    if dry_run:
        ok(f"Dry-run: would dump {parts} from /dev/block/mmcblk0 via /sdcard/ to {backup_dir} and verify ANDROID! + env CRC32.")
        return os.path.join(backup_dir, "boot_stock.img"), os.path.join(backup_dir, "env_stock.bin")

    for part in parts:
        ext = "bin" if part in ("env", "bootloader") else "img"
        out_file = os.path.join(backup_dir, f"{part}_stock.{ext}")
        start, size = get_partition_geometry(serial, part)
        info(f"Dumping {part} (start={start}, size={size} sectors) -> {os.path.basename(out_file)} ...")
        root_shell(serial, f"dd if=/dev/block/mmcblk0 of=/sdcard/{part}_stock.{ext} bs=512 skip={start} count={size}")
        adb(serial, "pull", f"/sdcard/{part}_stock.{ext}", out_file)
        adb_shell(serial, f"rm -f /sdcard/{part}_stock.{ext}", check=False)
        digest = sha256_file(out_file)
        sums.append(f"{digest}  {os.path.basename(out_file)}")
        ok(f"  {os.path.basename(out_file)} ({os.path.getsize(out_file)} bytes) SHA256={digest[:16]}...")

    with open(os.path.join(backup_dir, "sha256sums.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(sums) + "\n")

    boot_img = os.path.join(backup_dir, "boot_stock.img")
    env_bin = os.path.join(backup_dir, "env_stock.bin")
    with open(boot_img, "rb") as bf:
        if bf.read(8) != b"ANDROID!":
            die("boot_stock.img does not start with ANDROID! magic — aborting.")
    run([sys.executable, os.path.join(LIB_DIR, "envpatch.py"), "verify", env_bin])
    ok("Backups verified (ANDROID! header + env CRC32 valid).")
    return boot_img, env_bin


def unlock_bootloader(serial: str, env_bin: str, backup_dir: str, dry_run: bool) -> str:
    banner("STEP 5: Unlock Bootloader (U-Boot env + Cold Power-Cycle)")
    if dry_run:
        ok("Dry-run: would patch env (lock=10100000), write /dev/block/by-name/env, verify readback, and prompt user to PULL THE POWER PLUG.")
        return serial

    cur_state = adb_shell(serial, "getprop ro.boot.vbmeta.device_state", check=False)
    if cur_state == "unlocked":
        ok("Bootloader is already unlocked (ro.boot.vbmeta.device_state=unlocked). Skipping unlock.")
        return serial

    env_unlocked = os.path.join(backup_dir, "env_unlocked.bin")
    env_verify = os.path.join(backup_dir, "env_verify.bin")
    run([sys.executable, os.path.join(LIB_DIR, "envpatch.py"), "inspect", env_bin])
    run([sys.executable, os.path.join(LIB_DIR, "envpatch.py"), "unlock", env_bin, env_unlocked])
    run([sys.executable, os.path.join(LIB_DIR, "envpatch.py"), "verify", env_unlocked])

    if input("Ready to write unlocked env to /dev/block/mmcblk0 (env)? Type YES: ").strip() != "YES":
        die("Aborted before writing env.")

    env_start, _ = get_partition_geometry(serial, "env")
    adb(serial, "push", env_unlocked, "/sdcard/env_unlocked.bin")
    root_shell(serial, f"dd if=/sdcard/env_unlocked.bin of=/dev/block/mmcblk0 bs=512 seek={env_start} conv=notrunc && sync")
    adb_shell(serial, "rm -f /sdcard/env_unlocked.bin", check=False)

    root_shell(serial, f"dd if=/dev/block/mmcblk0 of=/sdcard/env_verify.bin bs=512 skip={env_start} count=256")
    adb(serial, "pull", "/sdcard/env_verify.bin", env_verify)
    adb_shell(serial, "rm -f /sdcard/env_verify.bin", check=False)
    run([sys.executable, os.path.join(LIB_DIR, "envpatch.py"), "verify", env_verify])
    ok("Unlocked env written and CRC32 readback verified!")

    print("\n" + "!" * 62)
    print("  ACTION REQUIRED — COLD POWER-CYCLE:")
    print("  1. PULL THE POWER PLUG from your Jio STB right now.")
    print("  2. Wait 5 seconds, then plug the power cable back in.")
    print("  3. Wait until the STB finishes booting to the home screen.")
    print("  (Do NOT use software reboot — a cold power-cycle is required)")
    print("!" * 62)
    input("\nPress ENTER once the STB has booted back up... ")

    if ":" in serial:
        run(["adb", "connect", serial], check=False)
    for _ in range(24):
        devs = [d for d in list_connected_devices() if d["serial"] == serial and d["state"] == "device"]
        if devs:
            break
        time.sleep(2)
    else:
        warn(f"Could not reconnect to {serial} (DHCP may have assigned a new IP).")
        new_dev = select_stb()
        serial = new_dev["serial"]

    new_state = adb_shell(serial, "getprop ro.boot.vbmeta.device_state", check=False)
    vboot = adb_shell(serial, "getprop ro.boot.verifiedbootstate", check=False)
    if new_state != "unlocked":
        die(f"Bootloader state is '{new_state}' (expected 'unlocked'). Did you pull the power plug?")
    ok(f"BOOTLOADER UNLOCKED! (device_state={new_state}, verifiedbootstate={vboot})")
    return serial


def extract_magisk_kit(dest_dir: str) -> list[str]:
    apk_path = os.path.join(LIB_DIR, "Magisk-v31.1.apk")
    os.makedirs(dest_dir, exist_ok=True)
    extracted = []
    with zipfile.ZipFile(apk_path, "r") as z:
        for zip_member, out_name in MAGISK_KIT_FILES.items():
            out_path = os.path.join(dest_dir, out_name)
            with z.open(zip_member) as src, open(out_path, "wb") as dst:
                shutil.copyfileobj(src, dst)
            extracted.append(out_path)
    return extracted


def patch_and_flash_magisk(serial: str, boot_img: str, backup_dir: str, dry_run: bool) -> None:
    banner("STEP 6: Patch boot_stock.img & Flash Magisk v31.1")
    with tempfile.TemporaryDirectory() as tmp:
        kit_dir = os.path.join(tmp, "magisk_kit")
        files = extract_magisk_kit(kit_dir)
        ok(f"Extracted {len(files)} armeabi-v7a Magisk kit files from Magisk-v31.1.apk.")
        if dry_run:
            ok("Dry-run: would push magisk_kit + boot_stock.img, run boot_patch.sh, verify new-boot.img, flash /dev/block/boot, install Magisk-v31.1.apk, and reboot.")
            return

        deploy_tr069_root(serial, dry_run=False)
        adb_shell(serial, "rm -rf /data/local/tmp/magisk_work && mkdir -p /data/local/tmp/magisk_work")
        adb(serial, "push", kit_dir, "/data/local/tmp/magisk_work/kit")
        adb(serial, "push", boot_img, "/data/local/tmp/magisk_work/boot_stock.img")

        info("Patching boot_stock.img on STB via boot_patch.sh ...")
        adb_shell(serial, "cd /data/local/tmp/magisk_work/kit && chmod 755 * && cp /data/local/tmp/magisk_work/boot_stock.img ./boot.img && BOOTMODE=true KEEPVERITY=true KEEPFORCEENCRYPT=false sh boot_patch.sh boot.img")

        patched_local = os.path.join(backup_dir, "boot_magisk.img")
        adb(serial, "pull", "/data/local/tmp/magisk_work/kit/new-boot.img", patched_local)

        if os.path.getsize(patched_local) != os.path.getsize(boot_img):
            die(f"Patched boot size mismatch ({os.path.getsize(patched_local)} != {os.path.getsize(boot_img)})!")
        with open(patched_local, "rb") as pf:
            if pf.read(8) != b"ANDROID!":
                die("Patched boot_magisk.img missing ANDROID! header!")
        ok(f"Verified boot_magisk.img ({os.path.getsize(patched_local)} bytes, SHA256={sha256_file(patched_local)[:16]}...)")

        if input("Flash boot_magisk.img to /dev/block/mmcblk0 (boot) now? Type YES: ").strip() != "YES":
            die("Aborted before flashing boot.")

        boot_start, _ = get_partition_geometry(serial, "boot")
        adb(serial, "push", patched_local, "/sdcard/boot_magisk.img")
        root_shell(serial, f"dd if=/sdcard/boot_magisk.img of=/dev/block/mmcblk0 bs=512 seek={boot_start} conv=notrunc && sync")
        adb_shell(serial, "rm -f /sdcard/boot_magisk.img /data/local/tmp/magisk_work", check=False)
        adb_shell(serial, "rm -rf /data/local/tmp/magisk_work", check=False)
        ok("Flashed boot_magisk.img to boot partition.")


def install_magisk_app(serial: str, dry_run: bool) -> None:
    banner("STEP 7: Install Magisk v31.1 & Reboot")
    if dry_run:
        ok("Dry-run: would install Magisk-v31.1.apk and reboot STB.")
        return
    info("Installing Magisk-v31.1.apk ...")
    adb(serial, "install", "-r", os.path.join(LIB_DIR, "Magisk-v31.1.apk"))
    ok("Rebooting STB into Magisk-rooted system ...")
    adb(serial, "reboot", check=False)
    print("\n[+] Done! After reboot, open Magisk -> Settings -> enable Zygisk & DenyList, and set Superuser to Prompt.")


def find_latest_backup_dir(model: str, required_file: str | None = None) -> str | None:
    if not os.path.isdir(BACKUPS_ROOT):
        return None
    candidates = sorted(
        (
            os.path.join(BACKUPS_ROOT, d)
            for d in os.listdir(BACKUPS_ROOT)
            if d.startswith(f"{model}_") and os.path.isdir(os.path.join(BACKUPS_ROOT, d))
        ),
        reverse=True,
    )
    for path in candidates:
        if required_file is None or os.path.isfile(os.path.join(path, required_file)):
            return path
    return None


def run_self_test(sample_env: str | None) -> None:
    banner("OFFLINE SELF-TEST (Zero STB Contact)")
    check_prerequisites()
    with tempfile.TemporaryDirectory() as tmp:
        kit_dir = os.path.join(tmp, "magisk_kit")
        files = extract_magisk_kit(kit_dir)
        assert len(files) == len(MAGISK_KIT_FILES)
        ok(f"Magisk kit extraction verified ({len(files)} files).")

        if sample_env and os.path.isfile(sample_env):
            unlocked = os.path.join(tmp, "env_unlocked.bin")
            run([sys.executable, os.path.join(LIB_DIR, "envpatch.py"), "verify", sample_env])
            run([sys.executable, os.path.join(LIB_DIR, "envpatch.py"), "unlock", sample_env, unlocked])
            run([sys.executable, os.path.join(LIB_DIR, "envpatch.py"), "verify", unlocked])
            ok(f"envpatch.py round-trip unlock + CRC32 verification passed on {os.path.basename(sample_env)}.")
        else:
            info("No sample env provided; skipped envpatch.py round-trip.")
    ok("All offline self-tests passed!")


def main() -> None:
    parser = argparse.ArgumentParser(description="jiostb-rooted: 1-Click Jio STB Root, Unlock & Magisk Tool")
    parser.add_argument("--target", help="ADB serial or IP[:port] (optional; opens interactive listing if omitted)")
    parser.add_argument(
        "--step",
        choices=["all", "backup", "unlock", "patch-boot", "install-magisk"],
        default="all",
        help="Run all steps (default) or a single step: backup, unlock, patch-boot, install-magisk",
    )
    parser.add_argument("--dry-run", action="store_true", help="Simulate all steps without modifying the STB")
    parser.add_argument("--self-test", action="store_true", help="Run offline self-test (no STB needed)")
    parser.add_argument("--sample-env", help="Optional stock env binary for --self-test")
    args = parser.parse_args()

    if args.self_test:
        run_self_test(args.sample_env)
        return

    check_prerequisites()
    dev = select_stb(args.target)
    verify_device_safety(dev, args.dry_run)

    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    new_backup_dir = os.path.join(BACKUPS_ROOT, f"{dev['model']}_{ts}")

    if args.step == "all":
        deploy_tr069_root(dev["serial"], args.dry_run)
        boot_img, env_bin = backup_partitions(dev["serial"], new_backup_dir, args.dry_run)
        serial = unlock_bootloader(dev["serial"], env_bin, new_backup_dir, args.dry_run)
        patch_and_flash_magisk(serial, boot_img, new_backup_dir, args.dry_run)
        install_magisk_app(serial, args.dry_run)
    elif args.step == "backup":
        deploy_tr069_root(dev["serial"], args.dry_run)
        backup_partitions(dev["serial"], new_backup_dir, args.dry_run)
    elif args.step == "unlock":
        deploy_tr069_root(dev["serial"], args.dry_run)
        bdir = find_latest_backup_dir(dev["model"], "env_stock.bin") or new_backup_dir
        env_bin = os.path.join(bdir, "env_stock.bin")
        if not os.path.isfile(env_bin) and not args.dry_run:
            _, env_bin = backup_partitions(dev["serial"], bdir, dry_run=False)
        elif not os.path.isfile(env_bin):
            info(f"Dry-run: would dump env_stock.bin into {bdir} first.")
        unlock_bootloader(dev["serial"], env_bin, bdir, args.dry_run)
    elif args.step == "patch-boot":
        bdir = find_latest_backup_dir(dev["model"], "boot_stock.img") or new_backup_dir
        boot_img = os.path.join(bdir, "boot_stock.img")
        if not os.path.isfile(boot_img) and not args.dry_run:
            deploy_tr069_root(dev["serial"], dry_run=False)
            boot_img, _ = backup_partitions(dev["serial"], bdir, dry_run=False)
        elif not os.path.isfile(boot_img):
            info(f"Dry-run: would dump boot_stock.img into {bdir} first.")
        patch_and_flash_magisk(dev["serial"], boot_img, bdir, args.dry_run)
    elif args.step == "install-magisk":
        install_magisk_app(dev["serial"], args.dry_run)


if __name__ == "__main__":
    main()
