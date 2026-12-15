# Tanjim's Khan's Print Station

A small self-hosted web app that turns the branch's shared course folders into a
**print station**. Anyone on the branch wifi opens one page, sees every worksheet
as a tile, picks the files, sets copies + finishing, and the Mac behind the page
sends the job to the Kyocera printer. No more opening files one by one.

- Tile grid of all PDFs from **Google Drive** (`Fall 2026 - Common Core`) and
  **Dropbox** (`SHSAT Weekly`), with thumbnails, page counts, search and folder
  navigation.
- Add more folder links from **Admin → Folder sources**: paste a Google Drive or
  Dropbox shared-folder link, give it a name, and it is indexed alongside the
  others with its own tab and folder tree.
- Copies per file (1–99), **double/single-sided**, **stapling**, paper size,
  tray, media type, quality, scale-to-fit.
- One button sends every selected file as its own CUPS job. Job status and
  cancel live in the page.
- Works on phones: scan the QR code in the Share panel.
- Light and dark theme toggle in the header.
- Folder tree sorted newest week first; expanding a folder never cascades open
  every descendant.
- Runs on any Mac on the same wifi; no accounts, no cloud hosting, no print
  dialog.

## Hosting: keep it on a branch Mac

Print Station has to run on a Mac on the **same wifi as the printer**, because it
sends print jobs through CUPS on that Mac. **GitHub Pages cannot host it**: Pages
only serves static files, so it cannot run the Python server, reach a branch
printer, or hold the library. (Pages on a private repository also requires a paid
GitHub plan.) GitHub Pages could only host a separate public landing page that
points staff to each branch's local station.

## Branding

The header uses `brand` and `subtitle` from `config.json`. The default brand is
**Tanjim's Khan's Print Station** with the subtitle *SHSAT · Common Core ·
Regents*. The logo lives at `static/logo.svg` and the favicon at
`static/favicon.svg`. The Jost and Montserrat fonts are bundled in `static/fonts`
under the SIL Open Font License.

---

## Install the Mac app (recommended)

1. Download **Tanjim-Khans-Print-Station-1.7.0.dmg** from the Releases page.
2. Open the DMG and drag **Tanjim's Khan's Print Station** to Applications.
3. First launch: **right-click the app → Open** (then Open again). The app is not
   signed/notarized yet, so macOS asks this once. After that it opens normally.
4. A small window opens and your browser opens the print station. Keep the
   window open while people print.
5. When you are done, click **Quit & free space** or close the window. That stops
   the site and deletes the PDFs downloaded for printing that day. Your library
   index, thumbnails, settings and Dropbox copy stay, so the next launch is fast.

The window shows the Branch and Bonjour addresses to give staff. Staff still use
the same website; nothing changes for them. If macOS asks about local network or
incoming connections, choose **Allow**.

- **Apple Silicon (arm64) Macs only** for now. Windows needs a separate build;
  the current app uses macOS printing and Quick Look.
- The app stores its settings and index in
  `~/Library/Application Support/Tanjim's Khan's Print Station/`.
- The Kyocera must be added in System Settings → Printers & Scanners.
- If an older terminal install is already running, quit it first.

The app is built with PyInstaller from `macapp/app.py`; the build script is
`scripts/build-macos-app.sh`.

---

## Access (the repository is private)

The GitHub repository is **private**. The owner adds each branch coordinator's
GitHub account as a collaborator (**repo → Settings → Collaborators and teams**).

Then, at the branch:

1. Sign in to GitHub and open
   https://github.com/TanjimHaque/shsat-print-station/releases/latest
2. Download **Tanjim-Khans-Print-Station-1.7.0.dmg** for the Mac app (recommended),
   or **print-station.zip** for the terminal install.
3. Open the DMG and drag the app to Applications, or unzip the zip and follow
   **Install from the zip** below.

### Terminal install (optional, needs a token)

A one-liner also works with a GitHub token that can see the repo:

```bash
TOKEN=ghp_...
curl -fsSL -H "Authorization: Bearer $TOKEN" -H "Accept: application/vnd.github.raw" \
  "https://api.github.com/repos/TanjimHaque/shsat-print-station/contents/scripts/install.sh?ref=main" \
  | PS_GITHUB_TOKEN=$TOKEN bash
```

It installs the latest source into `~/Applications/shsat-print-station`, starts
the site in that tab, and closing the tab stops the site and deletes the PDFs
downloaded for printing. To update later:

```bash
TOKEN=ghp_...
curl -fsSL -H "Authorization: Bearer $TOKEN" -H "Accept: application/vnd.github.raw" \
  "https://api.github.com/repos/TanjimHaque/shsat-print-station/contents/scripts/install.sh?ref=main" \
  | PS_GITHUB_TOKEN=$TOKEN PS_UPDATE=1 bash
```

## Install from the zip

1. Unzip `print-station.zip`, then right-click **`Start Print Station.command`**
   → **Open** (and **Open** again on the Gatekeeper warning the first time).
   It sets itself up on the first run (about a minute) and opens the site in a
   Terminal window.
2. **Keep the Terminal window open** while people print — closing it stops the
   site and frees the downloaded PDFs.
3. **`Close Print Station.command`** does the same stop + cleanup from outside
   that window, for example if the site was left running.

### Share it with the branch

The Start window shows three addresses:

```
Local:    http://127.0.0.1:8080
Branch:   http://192.168.1.200:8080
Bonjour:  http://tanjims-macbook-pro.local:8080
```

Give staff the **Bonjour** address when possible — it survives IP changes. The
**Branch** address is the fallback. Inside the app, the **Share** button shows the
same links plus a QR code for phones.

Whoever runs Print Station must keep the Mac awake and online; jobs print from
that Mac, not from the visitor's device. Plug it in and set **System Settings →
Battery → Prevent automatic sleeping when the display is off** (or run
`caffeinate -dimsu` in Terminal).

### Add the printer once

1. **System Settings → Printers & Scanners → Add Printer, Scanner, or Fax…**
2. Pick **Kyocera TASKalfa MZ5001i** (it appears over Bonjour) → **Add**.
3. Confirm the queue name matches the config:
   `lpstat -p` — usually `Kyocera_TASKalfa_MZ5001i`.
   If macOS named it differently, edit `printer.preferred` in `config.json`.

If no printer is found, the app shows "No printer" and refuses to submit jobs;
add the printer and reload the page.

### Word / Excel files (optional)

The shared Drive folder contains a few `.docx` files (answer keys, writing
diagnostics). CUPS cannot print them directly, so Print Station converts them to
PDF with **LibreOffice**. PDFs work without it; Office files show as disabled
until it is installed.

- `brew install --cask libreoffice` (the installer offers this), or download it
  from libreoffice.org.
- Restart Print Station afterwards; the conversion happens on demand and is
  cached.

---

## Using the print station

1. Pick a folder on the left (Drive weeks, or Dropbox folders) or search.
2. Click a tile to select it; set **copies** on the tile or in the bottom bar.
3. Choose **double-sided** and **staple** in the bottom bar (or *More options*
   for paper, tray, media, quality).
4. Optionally type who is printing, then **Send to printer**.
5. Watch the **Jobs** panel for `queued → processing → completed`. Cancel any job
   that is still queued.

**Typical class set:** select the classwork + answer key, copies `20`,
double-sided long edge, staple **Top left**, Send.

### Admin

The admin page is at `http://127.0.0.1:8080/admin?key=…` — the exact link is
printed in the Start window and on the banner's `/api/health` response when
opened from the Mac itself. There you can:

- see sync status and the last successful refresh, and force a refresh;
- see all jobs and cancel them;
- download a CSV of jobs;
- send a one-page test print.

---

## What is where

```
server.py                 entrypoint (banner, sync loop, job poller)
portal/
  config.py               config defaults + first-run generation
  db.py                   SQLite index and job history
  library.py              sync, lookup, thumbnails, merged PDFs
  printing.py             CUPS discovery, lp submission, status, cancel
  web.py                  JSON API + static files
  sources/drive.py        Google Drive shared-folder adapter
  sources/dropbox.py      Dropbox shared-folder adapter
  sources/links.py        Parse/validate pasted folder links
static/                   the single-page front end (no build step)
scripts/                  double-clickable install / run / service helpers
tests/                    pytest suite
data/                     index, cached PDFs, thumbnails (git-ignored)
config.json               your settings (git-ignored)
```

The library is refreshed automatically every 6 hours and whenever someone presses
**Refresh**. The server downloads each PDF the first time it is previewed,
thumbnailed or printed, then keeps it in `data/cache`.

---

## Add another folder

1. Open **Admin** (the gear icon on the branch Mac, or **Admin settings** in the Mac app).
2. In **Folder sources**, paste the folder link and optionally give it a name.
3. Click **Add & index**. The app detects Google Drive vs Dropbox, gives the
   source its own sidebar tab and folder tree, and syncs it immediately.
4. When it finishes, staff see the new tab on the print station.

- **Google Drive:** the folder must be shared with “Anyone with the link”. Paste
  the folder link (`https://drive.google.com/drive/folders/...`), not a file link.
- **Dropbox:** open the folder, choose **Share → Copy link**, and paste that
  shared-folder link.
- **Remove** deletes that source's index rows, cached copies and thumbnails from
  this Mac; the cloud folder itself is never changed.
- The list is saved in `config.json`; adding a folder does not require a restart.
  The sync loop picks it up and only crawls folders whose own cache is stale.

## Configuration (`config.json`)

| Key | Meaning |
| --- | --- |
| `brand`, `subtitle` | Text in the app header. |
| `host`, `port` | `0.0.0.0:8080` shares on the LAN. Use `--local` to bind to 127.0.0.1 only. |
| `printer.preferred` | CUPS queue used by default. |
| `sources` | List of folder sources. Each entry has `id`, `type` (`drive` or `dropbox`), `enabled`, `label`, and either `folder_id` (Drive) or `url` (Dropbox). |
| `sync.ttl_minutes` | How often the library refreshes. |
| `sync.request_delay_ms` | Politeness delay between Google folder requests. |
| `sync.max_drive_folders` | Safety cap on the crawl. |
| `sync.max_dropbox_zip_mb` | Refuse to download a folder zip bigger than this. |
| `printing.copies_max` / `pages_max` / `lines_max` | Per-request guardrails. |
| `printing.dry_run` | `true` logs the `lp` command instead of printing. |
| `printing.default_options` | Defaults for the options bar. |
| `access.admin_key` | Secret for the admin page. Rotate by editing and restarting. |
| `access.print_per_minute` | Per-IP print request limit. |
| `cache.max_files_mb` / `cache.max_thumbs_mb` | Caps for the downloaded PDF and thumbnail caches; oldest files are evicted automatically. |

Add, label or remove folder links from **Admin → Folder sources**. The list is
saved to `config.json`; each source gets its own tab and folder tree. Older
single-object `sources` configs are migrated automatically. Avoid changing a
source's `id` after it has been indexed, since cached rows and file URLs use it.

### CLI

```
./.venv/bin/python server.py                 # normal run
./.venv/bin/python server.py --local         # this Mac only
./.venv/bin/python server.py --port 8090     # another port
./.venv/bin/python server.py --dry-run       # never touch CUPS
./.venv/bin/python server.py --sync-only     # refresh the library and exit
./.venv/bin/python server.py --no-sync       # serve without background sync
```

---

## Security and privacy

- The page is **LAN only**: there is no internet exposure and no account login.
  Anyone on the wifi can print, open the jobs list, and see filenames. That is the
  intended branch behavior.
- The admin key is a shared secret; do not post the admin URL in the group chat.
  Rotate it in `config.json` and restart.
- No file uploads; the server only stores PDFs from the two configured folders and
  thumbnails.
- Jobs are sent with argument lists, never through a shell, so filenames cannot
  inject commands.
- The Google and Dropbox links are public "anyone with the link" shares; keep
  them that way or the refresh will show an error (the previous library is kept).

---

## Troubleshooting

**"No printer" / jobs fail immediately** — add the Kyocera in System Settings,
then run `lpstat -p` in Terminal to confirm the queue name; update
`printer.preferred` if needed.

**Other devices cannot reach the page** — check the Mac is on the same wifi
(guest networks often isolate clients), that the firewall allows incoming
connections (`System Settings → Network → Firewall`), and use the **Branch** IP
inside the app's Share panel.

**The page stops working when the laptop sleeps** — that is expected: the Mac is
the print server. Use the background service and prevent sleep while plugged in.

**Library empty or "sync failed"** — open the admin page; it shows the last
successful refresh and the error. Usually the shared link changed or the wifi is
down. The old library stays browsable.

**Drive is slow the first time** — the first refresh walks every week/grade
folder (a few hundred small requests). Later refreshes are fast.

**Wrong paper size** — leave paper on **Auto (from file)**; if the PDF mixes
sizes, pick Letter explicitly.

**"Could not be executed because you do not have appropriate access privileges"**
— the `.command` lost its executable bit, which happens when a single file is
copied out of an archive instead of unzipped. Unzip the package (or the full
release zip), or run this once in Terminal:

```
chmod +x "Start Print Station.command" "Close Print Station.command"
```

**Staple on the wrong corner** — staple choices are labelled by the corner the
staple actually lands on (*Top left*, *Top right*, *Bottom left*, *Bottom
right*, plus the two-staple edge options). They are calibrated for the branch
Kyocera, whose finisher applies IPP staple templates 180° from their names. If a
replacement printer differs, adjust `OPTION_LABELS["staple"]` in
`portal/printing.py`.

---

## Development

```
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.txt pytest
.venv/bin/python -m pytest
.venv/bin/python server.py --dry-run --no-sync
```

Tests cover the Drive listing parser, Dropbox zip sync (including zip-slip),
CUPS option mapping, tag extraction, the test page PDF, admin auth and the API
basics.

### Publishing to GitHub

```
git init
git add .
git commit -m "Print Station: LAN print portal for course material"
gh repo create <your-name>/print-station --private --source . --push
```

The defaults in `portal/config.py` and `config.example.json` carry the two
"anyone with the link" share URLs for the course material, so publishing this
repository publicly also publishes those links. Keep it private, or replace the
two values with placeholders first.

For a download link, create a release zip (the top-level folder is required):

```
git archive --format=zip --prefix=shsat-print-station/ --output=print-station.zip HEAD
```

Attach `print-station.zip` to the GitHub release. The terminal installer and the
Start/Close scripts depend on that asset name:

```
# private repo: authorized users install with a token
TOKEN=ghp_...
curl -fsSL -H "Authorization: Bearer $TOKEN" -H "Accept: application/vnd.github.raw" \
  "https://api.github.com/repos/<user>/<repo>/contents/scripts/install.sh?ref=main" \
  | PS_GITHUB_TOKEN=$TOKEN bash
```

## License

MIT. See `LICENSE`.
