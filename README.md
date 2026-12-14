# jiostb-rooted

1-Click bootloader unlock, stock partition backup, and Magisk (`v31.1`) root installer for Jio Set-Top Boxes (`franklin`, Android 11 / JioOS 2.0).

---

## Supported Set-Top Boxes

| Model | Board / Codename | OS / ABI | Status |
| :--- | :--- | :--- | :--- |
| **`JHSC200`** (`UHDHybridSTB`) | `franklin` | Android 11 (`armeabi-v7a`) | Verified (`11.4.5/20261104`) |
| **`JHSD200`** (v3) | `franklin` | Android 11 (`armeabi-v7a`) | Verified (`11.3.46/20260917`) |

> **Safety Guard:** `root_stb.py` checks `ro.product.model` and `ro.product.device` before running and refuses phones or unsupported hardware.

---

## Prerequisites
1. **Network ADB enabled** on your Jio STB (port `5555`).
   - **Fresh / locked STB?** Enable Network ADB first using one of these TR-069 Stage 1 unlock tools:
     - **[stb-enhance](https://github.com/adityaraj3136/stb-enhance)** — Run `UNLOCK_ADB.bat` (Windows) or `./UNLOCK_ADB.sh` (Linux) from the repo to unlock ADB on a factory-stock box.
     - **[sideload-jiostb](https://github.com/ilikechocopies/sideload-jiostb)** — Run `jhs/run_acs.sh` to enable Network ADB via TR-069.
2. **`adb`** (Android Platform-Tools) and **Python 3.8+** installed on your PC and added to `PATH`.
3. PC and STB on the **same Wi-Fi / LAN**.

---

## 1-Click Usage

- **Windows:** Double-click **`1-Click-Root.bat`** (or run `python root_stb.py --dry-run` to preview safely).
- **macOS / Linux:** Run **`./1-Click-Root.sh`** (or `python3 root_stb.py`).

### What the Tool Does Automatically
1. **STB Listing & Network Scan:** Lists all connected ADB devices, or lets you scan your local `/24` subnet for port `5555` / enter your STB IP manually.
2. **Pre-Flight Check:** Confirms `armeabi-v7a`, `franklin`, and `ro.crypto.state=unsupported` (warns if encrypted).
3. **Temporary Root (`tr069native`):** Enables `insight.tr069.client` if needed and deploys `lib/Tr069Exec.jar` for `uid=0` access.
4. **Full Stock Backup:** Dumps `boot`, `env`, `dtbo`, `vbmeta`, and `bootloader` to `backups/<model>_<timestamp>/` with `sha256sums.txt`, and verifies `ANDROID!` + `env` CRC32.
5. **Bootloader Unlock:** Patches `env` (`lock=10100000`) via `lib/envpatch.py`, flashes `/dev/block/by-name/env`, and verifies CRC32 readback.
6. **Cold Reboot (Pull the Plug):** Pauses and instructs you to **unplug the STB power cable** for 5 seconds and plug it back in (software reboot does not commit the U-Boot `env` unlock on `JHSC200`). Reconnects and confirms `unlocked` / `orange`.
7. **Auto Magisk Patch & Flash:** Extracts `armeabi-v7a` `magisk_kit` from `lib/Magisk-v31.1.apk`, patches `boot_stock.img` on-device via `boot_patch.sh`, verifies `boot_magisk.img` size + `ANDROID!` header, flashes `/dev/block/by-name/boot`, installs `Magisk-v31.1.apk`, and reboots.

---

## Post-Root Setup
1. Open **Magisk** on the STB → **Settings**:
   - Enable **Zygisk**
   - Enable **Enforce DenyList** → add banking/streaming apps that check root (e.g., `in.startv.hotstartvonly`, `com.jio.media.jiotvplus`).
   - Set **Automatic Response** to **Prompt** (and approve `Shell` when prompted).

---

## Dry-Run & Offline Self-Test
- Preview without touching any device:
  ```bash
  python root_stb.py --dry-run
  ```
- Offline self-test (verifies `Magisk-v31.1.apk` kit extraction and `envpatch.py` CRC32 round-trip):
  ```bash
  python root_stb.py --self-test --sample-env path/to/env_stock.bin
  ```

## Credits & Upstream Repos
- **[stb-enhance](https://github.com/adityaraj3136/stb-enhance)** — 1-click TR-069 ADB unlock (`UNLOCK_ADB.bat` / `UNLOCK_ADB.sh`) and Jio STB enhancement suite ([showcase](https://adityaraj3136.github.io/stb-enhance/)).
- **[sideload-jiostb](https://github.com/ilikechocopies/sideload-jiostb)** — TR-069 Stage 1 Network ADB enablement (`jhs/run_acs.sh`).
- **[jio-stb-root-tools](https://github.com/Massacre80/jio-stb-root-tools)** — Upstream root toolkit (`Tr069Exec.jar`, `envpatch.py`, and `jio_stb_root.sh`).
