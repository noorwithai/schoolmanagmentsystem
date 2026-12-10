# Selling and installing at schools

Each school gets its own copy, installed on one office PC. Other computers at the school open it in
a browser. The school's data stays on its own PC and the system works without internet. Each copy
needs a **license key** from you to run.

## 1. Build the installer (on your PC)

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build-installer.ps1
```

The output is `installer\output\SunlightSMS-Setup-<version>.exe` (about 32 MB). The version number
comes from `app_version` in `backend/app/core/config.py`. Raise it for every release.

The build needs PyInstaller (`backend\.venv\Scripts\pip install -r backend\requirements-build.txt`),
Node, and Inno Setup 6. To use your own product name and publisher, edit the `#define` lines at the
top of `installer/sms.iss`.

## 2. Make each school its own installer (recommended)

One command issues the school's license key and builds an installer with that key inside:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build-school-installer.ps1 -School "Al-Noor Grammar School" -Years 1 -Note "INV-104"
```

The output is `installer\output\SunlightSMS-Setup-<version>-Al-Noor-Grammar-School.exe`. Copy it to a
USB stick and install it on the school's office PC. There is no key to type: it opens straight at the
setup wizard with the school's name filled in.

| Option | Meaning |
|---|---|
| `-Years 1` / `-Months 1` / `-Expires 2027-12-31` / `-Lifetime` | how long the license lasts |
| `-Campuses 2` | most campuses the school may create (default: any number) |
| `-Note "INV-104"` | for your records only, such as an invoice number |
| `-KeyFile renewal.txt` | build with a key you already issued, instead of issuing a new one |

Notes:
- Each school's installer only takes about 15 seconds to build. The program files are built once and
  shared by every school; the script rebuilds them by itself when the version or any source file
  changed.
- Only give a school **its own** installer: it carries that school's license.
- **Renewals**: build a new installer for the school with a later end date, or just send the
  new key (see below). Re-running an older installer never shortens a license that was renewed since.
- The plain `SunlightSMS-Setup-<version>.exe` from step 1 has no key inside. Use it for **updates**,
  since it is the same for every school, or for installs where the school types the key in itself.

### A trial installer for anyone

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build-school-installer.ps1 -TrialDays 30
```

The output is `installer\output\SunlightSMS-Setup-<version>-Trial-30-days.exe`. Give the same file to
any school that wants to try the system:
- Each PC gets **30 days from the day it is installed**, so it doesn't matter when you hand it over.
- The setup wizard starts with an empty school name.
- A blue bar shows "Trial version: N days left". On day 31 it stops at **Trial ended**, with no grace
  days.
- Everything entered during the trial is kept. When the school buys, send them a normal key with
  `license-tool.py issue --school "…"` and they enter it on the Trial ended screen, or under
  **License** before then. The system carries on with all their data.
- The start date is kept in the data folder and in the Windows registry. Uninstalling, deleting the
  data folder, reinstalling or setting the PC's clock back does not restart the trial.
- Limit: someone who knows to clean the registry as well, or reinstalls Windows, gets a new trial.
  Every trial that works offline has this weakness.
- Trial keys are numbered `T<year>-NNNN` in your log. Make a new trial key (a new installer) whenever
  you like; one key can serve every school.

### Issuing a key on its own

For a renewal, or a school that installs the plain installer:

```powershell
backend\.venv\Scripts\python.exe scripts\license-tool.py issue --school "Al-Noor Grammar School" --years 1 --note "INV-104"
```

It takes the same options (`--years`, `--months`, `--expires`, `--lifetime`, `--trial-days`, `--campuses`, `--note`). Send the
printed `SMS1.…` key to the school by WhatsApp or e-mail. Other commands:
- `license-tool.py list` shows every key you have issued (kept in `license-vendor/issued.csv`).
- `license-tool.py check <key>` reads a key back.

> **Protect `license-vendor/private.key`.** It is what makes your keys genuine.
> - Back it up off this PC, for example on a USB stick or in a password manager.
> - Never send it to anyone and never put it in the installer or in git. `.gitignore` already
>   excludes it.
> - If it leaks, anyone can make keys. If it is lost, you cannot renew the schools you have sold
>   to until you ship them a new build with a new key pair.

## 3. What happens at the school

1. You (or they) run the school's installer as administrator.
   - The installer asks for the port (8000 by default) and whether other PCs may connect. Saying
     yes opens that port in Windows Firewall for private and domain networks.
   - The "Ready to install" page shows who the copy is licensed to.
   - The server is registered to start automatically with Windows, in the background, as a
     scheduled task called "Sunlight SMS Server". It restarts itself if it stops.
2. The setup wizard opens, already filled in with the school name from the license, and they create
   their administrator account. With the plain installer, they first see **Activate this copy**
   and paste the key.
3. Other PCs open `http://<office-pc-name-or-IP>:8000`.

**Where the data is:** `C:\ProgramData\SunlightSMS`. It holds the database (`sms.db`), uploads,
logs, `license.key` and `server.json` (the port setting).

## Renewals and expiry

- **30 days before the end date**, administrators see a yellow reminder bar.
- **After the end date**, a red bar counts down a **7-day grace period**.
- **When the grace period is over**, the system stops at a "License ended" screen. **No data is
  lost.**

To renew, issue a new key with `issue --school "…" --years 1`. The school enters it in
**Account menu → License → Enter a renewal key**, or on the "License ended" screen. Only
administrators can replace a key that still works.

Keys are tied to a school, not to a PC. A school can move to a new computer with the same key.

## Updates

Send the new `SunlightSMS-Setup-<new version>.exe` and the school installs it over the old one:
- The installer stops the server and replaces the program.
- The school's data and license are kept.
- On first start, the data is **backed up automatically** (a "Before update" backup in
  `C:\ProgramData\SunlightSMS\backups`) and then upgraded.

**Uninstalling** removes the program, the startup task and the firewall rule. It keeps the data
folder.

## Backups

The server backs up the school's data by itself. Show the school's administrator **System → Backups**:

- **Daily backup** at 13:00 by default; the last 30 are kept. If the PC is off at that time, the backup
  happens when it is next on. Each backup is one zip file in `C:\ProgramData\SunlightSMS\backups`
  holding the database, photos and attachments.
- **Also copy each backup to**: set this to a USB drive or second disk (for example `E:\School backups`)
  at installation. Backups only on the same PC are lost with its disk. If the drive is unplugged the
  page shows a warning, and the missed copies are made when it is plugged back in. A network share
  works only if the PC's own account may write to it (the server runs as the Windows SYSTEM account).
- **Back up now**, **Download** and **Upload a backup** for manual copies.
- **Restore** replaces all data with a backup. A "Before restore" copy is made first, so a restore can
  be undone by restoring that copy.
- **Moving to a new PC**: download a backup on the old PC (or take it from the USB drive), install on
  the new PC, activate with the same license key, and on the setup screen click
  **Restore from a backup file** instead of filling in the wizard. Everyone signs in as before.

Only the Super Administrator can download, restore, delete or change these settings (a backup holds
all the school's data). Principals and owners can see the list and click Back up now.

## Before you sell: code signing

The installer and `sms-server.exe` are **not digitally signed**. This causes two problems on
school PCs:
- On Windows 10/11, SmartScreen shows "Windows protected your PC". The school must click **More
  info → Run anyway**.
- On PCs with **Smart App Control** switched on, Windows **blocks the program completely**. Some
  newly set-up Windows 11 PCs have this, and so does your development PC.

The fix is a **code-signing certificate**. Once `installer\signing.json` exists, the build script
signs everything by itself: the program files, the installer and its uninstaller. It then checks the
signatures and stops if any is missing or untrusted.

### Step 1: buy a certificate (only you can do this)

You must prove who you are, so it takes a few days to a few weeks. Pick one:

| Option | Roughly | Notes |
|---|---|---|
| **Microsoft Trusted Signing** (Azure, also called Artifact Signing) | US$10 / month | Cheapest. Only for organisations and individuals in the countries Microsoft accepts; check on Azure first. Signing happens in the cloud, nothing to plug in. |
| **OV code-signing certificate** from Sectigo, SSL.com, DigiCert or a reseller | US$200–500 / year | Available in more countries. Since 2023 it comes on a **USB token** or a **cloud signing service** (no plain file). Choose the token or cloud option the seller offers for Windows. |

Notes:
- Buy it in the **exact name you sell under** (your business, or your own name if a sole trader). That
  name is what schools see as the "Publisher".
- Then change `#define Publisher` at the top of `installer\sms.iss` to that same name.
- SmartScreen's "Windows protected your PC" can still appear for the first few weeks of a new
  certificate, until enough PCs have run it. Smart App Control accepts the program as soon as it is
  signed.

### Step 2: get signtool

If the Windows SDK is not installed, download Microsoft's signtool into `build\tools` (about 22 MB):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\get-signtool.ps1
```

Add `-TrustedSigning` if you chose Microsoft Trusted Signing; it also downloads Microsoft's signing
client and prints the path of its `Azure.CodeSigning.Dlib.dll`.

### Step 3: create installer\signing.json

Copy `installer\signing.example.json` to `installer\signing.json`. Git ignores this file; keep it on
your build PC only.

**For a token or cloud certificate**:
1. Install the seller's software and plug in the token or sign in.
2. Find the certificate's thumbprint by running
   `Get-ChildItem Cert:\CurrentUser\My -CodeSigningCert | Format-List Subject, Thumbprint`.
3. In `signing.json`, set `"method": "certificate"` and paste the thumbprint. Keep the seller's
   timestamp address if they give one; otherwise the DigiCert one in the example works for any
   certificate.

**For Microsoft Trusted Signing**:
1. Create the signing account and certificate profile in Azure.
2. Give your Azure user the *Trusted Signing Certificate Profile Signer* role.
3. Install the Azure CLI and run `az login` before each build.
4. In `signing.json`, set `"method": "trusted-signing"` and fill in `endpoint` (the region of your
   account), `account`, `profile` and the `dlib` path printed in step 2.

### Step 4: build as usual

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build-installer.ps1
```

When the build finishes it shows "Signed by: …". Right-click the setup file and choose **Properties
→ Digital Signatures** to see it. Then run it on a PC with Smart App Control on: it should install
without being blocked.

Until you have a certificate, test installs on a PC without Smart App Control.

## Limits of the protection

License keys can't be forged or edited: they are signed with Ed25519, and each copy checks the
signature. But the program runs on the school's own computer, so a skilled person could still
modify the program to skip the check. Keys stop casual copying and make renewals enforceable. They
are not DRM. Your stronger protection is support and updates, which only licensed schools receive
from you.
