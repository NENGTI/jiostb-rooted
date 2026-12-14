# jiostb-rooted

1-Click bootloader unlock, stock partition backup, and Magisk (`v31.1`) root installer for Jio Set-Top Boxes (`franklin`, Android 11 / JioOS 2.0).

---

## Supported Set-Top Boxes

| Model | Board / Codename | OS / ABI | Status |
| :--- | :--- | :--- | :--- |
| **`JHSC200`** (`UHDHybridSTB`) | `franklin` | Android 11 (`armeabi-v7a`) | Verified (`11.4.5/20261104`) |
| **`JHSD200`** (v3) | `franklin` | Android 11 (`armeabi-v7a`) | Verified (`11.3.46/20260917`) |

> **Safety Guard:** `root_stb.py` checks `ro.product.model` and `ro.product.device` before running and refuses phones or unsupported hardware.
>
> **Is It Safe?** Generally, **yes** — as long as you follow the prompts and do not unplug power during a partition write. The tool dumps and verifies full stock backups (`boot`, `env`, `dtbo`, `vbmeta`, `bootloader`) with SHA-256 and checks `ANDROID!` headers and U-Boot `env` CRC32 checksums before flashing anything. Tested and worked on the **first try** on `JHSC200`.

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

## Step-by-Step Scripts (Run One Step at a Time)

If you prefer to run each stage individually instead of 1-Click:

| Step | Windows | macOS / Linux | CLI Equivalent | What It Does |
| :--- | :--- | :--- | :--- | :--- |
| **1. Backup** | `Step-1-Backup.bat` | `./Step-1-Backup.sh` | `python root_stb.py --step backup` | Dumps `boot`, `env`, `dtbo`, `vbmeta`, `bootloader` + `sha256sums.txt` into `backups/` |
| **2. Unlock BL** | `Step-2-Unlock-Bootloader.bat` | `./Step-2-Unlock-Bootloader.sh` | `python root_stb.py --step unlock` | Patches `env`, flashes it, verifies CRC32, and guides the cold power-plug reboot |
| **3. Patch Boot** | `Step-3-Patch-Boot.bat` | `./Step-3-Patch-Boot.sh` | `python root_stb.py --step patch-boot` | Patches `boot_stock.img` with Magisk (`boot_patch.sh`), verifies `ANDROID!`, and flashes `boot` |
| **4. Install Magisk** | `Step-4-Install-Magisk.bat` | `./Step-4-Install-Magisk.sh` | `python root_stb.py --step install-magisk` | Installs `Magisk-v31.1.apk` and reboots the STB |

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

## Manual Step-by-Step Guide (Without 1-Click)

If you prefer to run every step yourself instead of using `1-Click-Root`:

1. **Connect via ADB & verify device:**
   ```bash
   adb connect <STB_IP>:5555
   adb -s <STB_IP>:5555 shell getprop ro.product.model
   ```
2. **Deploy `Tr069Exec.jar` for temporary `uid=0` shell:**
   ```bash
   adb -s <STB_IP>:5555 push lib/Tr069Exec.jar /data/local/tmp/Tr069Exec.jar
   adb -s <STB_IP>:5555 shell 'cat << "EOF" > /data/local/tmp/root.sh
   #!/system/bin/sh
   CLASSPATH=/data/local/tmp/Tr069Exec.jar exec /system/bin/app_process / Tr069Exec exec 14 "$1"
   EOF
   chmod 755 /data/local/tmp/root.sh
   /data/local/tmp/root.sh "id"'
   ```
   *(You should see `uid=0(root)`.)*
3. **Back up stock partitions (`boot`, `env`, `dtbo`, `vbmeta`, `bootloader`):**
   ```bash
   for p in boot dtbo vbmeta bootloader; do
     adb -s <STB_IP>:5555 shell "/data/local/tmp/root.sh 'dd if=/dev/block/by-name/${p} of=/data/local/tmp/${p}_stock.img bs=4096 && chmod 644 /data/local/tmp/${p}_stock.img'"
     adb -s <STB_IP>:5555 pull /data/local/tmp/${p}_stock.img ./backups/${p}_stock.img
   done
   adb -s <STB_IP>:5555 shell "/data/local/tmp/root.sh 'dd if=/dev/block/by-name/env of=/data/local/tmp/env_stock.bin bs=4096 && chmod 644 /data/local/tmp/env_stock.bin'"
   adb -s <STB_IP>:5555 pull /data/local/tmp/env_stock.bin ./backups/env_stock.bin
   ```
4. **Patch & flash U-Boot `env` to unlock the bootloader:**
   ```bash
   python lib/envpatch.py verify backups/env_stock.bin
   python lib/envpatch.py unlock backups/env_stock.bin backups/env_unlocked.bin
   python lib/envpatch.py verify backups/env_unlocked.bin
   adb -s <STB_IP>:5555 push backups/env_unlocked.bin /data/local/tmp/env_unlocked.bin
   adb -s <STB_IP>:5555 shell "/data/local/tmp/root.sh 'dd if=/data/local/tmp/env_unlocked.bin of=/dev/block/by-name/env bs=4096 conv=notrunc,fsync && sync'"
   ```
   Verify the flash by pulling `/dev/block/by-name/env` back (`bs=4096 count=32`) and running `python lib/envpatch.py verify`.
5. **Cold reboot (Pull the Plug):**
   - **Unplug the STB power cable** for 5 seconds, then plug it back in (a software `adb reboot` does not commit the U-Boot `env` unlock).
   - Reconnect with `adb connect <STB_IP>:5555` and check `getprop ro.boot.vbmeta.device_state` (`unlocked`) or `getprop ro.boot.verifiedbootstate` (`orange`).
6. **Patch `boot_stock.img` with Magisk & flash:**
   - Extract `assets/boot_patch.sh`, `assets/util_functions.sh`, and `lib/armeabi-v7a/lib*.so` (`busybox`, `magiskboot`, `magiskinit`, `magisk`, `init-ld`, `magiskpolicy`) from `lib/Magisk-v31.1.apk` into a `kit/` folder and push `kit/` + `backups/boot_stock.img` to `/data/local/tmp/magisk_work/`.
   - Run on-device patch & flash:
     ```bash
     adb -s <STB_IP>:5555 shell "/data/local/tmp/root.sh 'cd /data/local/tmp/magisk_work/kit && chmod 755 * && cp ../boot_stock.img ./boot.img && KEEPVERITY=true KEEPFORCEENCRYPT=false sh boot_patch.sh boot.img'"
     adb -s <STB_IP>:5555 shell "/data/local/tmp/root.sh 'dd if=/data/local/tmp/magisk_work/kit/new-boot.img of=/dev/block/by-name/boot bs=4096 conv=fsync && sync'"
     adb -s <STB_IP>:5555 install -r lib/Magisk-v31.1.apk
     adb -s <STB_IP>:5555 reboot
     ```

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

---

## Disclaimer
This project is provided **"as is"** for educational and personal use. Unlocking the bootloader and flashing modified boot/environment partitions always carries an inherent risk of bricking your device, causing bootloops, or voiding your warranty. **The author is not responsible for any damage, bricked devices, data loss, or warranty issues** resulting from the use of this tool or guide — proceed at your own risk, and always keep your `backups/` folder safe.
