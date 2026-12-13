# Veero Solutions — HSE & Quality, on-site software
*Innovate. Optimize. Scale.*

Camera-based detection (IP cameras, and analog cameras through a DVR / XVR) of **HSE risks** (fire, smoke, missing PPE, falls, spills, blocked exits, restricted zones, vehicles near people) and **quality issues**
(dirt or foreign objects near food / product, missing hygiene gear, pests, cold-chain breaks). The right manager is alerted, and everything is sent to the Veero platform
(`veero-cloud`) where the administration sees both domains, reports and the register of expiring equipment.

> **What the camera can see depends on the detection models loaded.** Out of the box: person in a forbidden zone, person on the ground, person too close to a vehicle,
> obstacle in front of an exit, forbidden object in a food zone. Fire, smoke, PPE, dirt, pests… need a model trained for them → **read `MODELS.md`**.

## Two parts, two places
| Part | Runs | What it does |
|---|---|---|
| **This software** (`gui_app.py` / `Veero.exe`, or `run.py`) | a PC at the client's site | reads the camera, detects, decides, alerts on Telegram, sends numbers and events to the platform |
| **Platform** (`veero-cloud`: Vercel + Supabase) | the cloud | dashboards for the administration, alerts page for the two managers, reports, register of deadlines |

Only numbers and events leave the computer — never video or images. Faces are always pixelated in the live view.

## Windows app — the easy way
1. Build once: double-click `build.bat` (needs Python 3.10–3.12 from python.org). It builds in `%LOCALAPPDATA%\VeeroBuild` and copies the result to `dist\Veero\Veero.exe`.
   If `dist` cannot be created in your folder (OneDrive / antivirus / protected folders such as Music or Documents), the exe is still in `%LOCALAPPDATA%\VeeroBuild\dist\Veero`. Keep the program in a plain folder such as `C:\veero-software` (optional: compile `installer.iss` with Inno Setup for a `Veero-Setup.exe`).
2. Put the address of your platform (the Cloudflare or Vercel website) in `config.yaml` next to the app: `platform_url: "https://your-site.example"`. The client's administration creates its account on the platform and finds **Compte → Site ID + pairing code**.
3. Open Veero, type the **site ID** and the **pairing code**, then **Add a camera or a DVR / XVR**: IP cameras, the channels of a DVR / XVR / NVR (analog cameras), phones, webcams… **Test** each one, then **Connect**. Several cameras open on a **camera wall** (pages of 2×2 to 5×5, "Risks only" filter, click a tile to open a camera). Everything about camera types, DVR settings and big installations (90 cameras) is in `CAMERAS.md`.
4. Pick a camera tab, click **Draw a zone**, click the corners of an area on the picture, press **Add zone**, then in the dialog: name it, choose **HSE** or **Quality** (which manager is alerted), and tick what to watch there. Repeat for each area. **Edit** edits a zone, **x** deletes it.
5. Done: risks appear in the live view and on the platform; the HSE manager and the quality manager are alerted.

Settings and zones are remembered in `%APPDATA%\Veero`. A `config.yaml` next to the exe overrides thresholds, detection models and Telegram (see the comments inside it).

## How a risk lives
```
seen for N seconds  →  DETECTED   → alert to the manager of that domain (Telegram + platform)
not taken in charge  →  ESCALATED  → alert to the administration (once)
gone for M seconds   →  RESOLVED   → handling time stored; credited to the manager who tapped "pris en charge" on the platform
```
`N`, `M` and the escalation delay depend on the risk (fire: 2 s / 15 s / 60 s). Change them in `config.yaml → thresholds → risk`.
The managers tap **Pris en charge** on their phone (in the employee mobile app); the app learns it within seconds and stops escalating.

## Alerts
Telegram: one bot, up to three chats (`telegram:` in `config.yaml`): `hse_chat_id`, `quality_chat_id`, `admin_chat_id`. Every message starts with `[Site name]`.
The software also reads the platform's **register** (extinguishers, lots, calibrations, certificates with an expiry date) and tells the right manager once a day about what is expired or close.

## Command line (headless / several sites)
```bash
pip install -r requirements.txt
python run.py --config config.sites.example.yaml --demo     # simulated risks, no camera needed
python run.py --only usine-oran --source http://PHONE_IP:8080/video
```
Cloud: set `VEERO_PAIR_CODE=XXXX-XXXX-XXXX` (or `VEERO_PAIR_CODES=id1=CODE1,id2=CODE2`; optional `VEERO_SITE=https://your-app.vercel.app`).
Draw zones for `config.sites.example.yaml` with `python tools/zones.py --source <camera>`.

## Tools
* `tools/benchmark.py` — how many cameras can THIS PC follow with your models?
* `tools/try_models.py` — run your models on a photo / video, see class names and false alarms **before** installing.
* `tools/zones.py` — draw zones on a camera picture and print them as YAML.
* `tools/sync_catalog.py` — regenerate `engine/catalog.py` after changing risk types in the platform's `hse.js`.

## Files
`engine/risks.py` decisions (pure logic, tested) · `engine/vision.py` detectors + privacy blur · `engine/desktop.py` camera + monitor + preview · `engine/cloud.py` platform link ·
`engine/notifier.py` Telegram · `engine/reminders.py` register deadlines · `engine/report.py` daily / monthly text report · `engine/catalog.py` risk names (FR/EN/AR) ·
`gui_app.py` window · `tests/` (`pip install pytest` then `pytest tests`).

## Legal note
Tell staff and visitors that cameras are in use, and check Algerian data-protection rules (law 18-07) before deploying. Veero is an aid to prevention: it does not replace certified fire-detection
systems, the HSE or quality manager, or legal inspections. Check the licence of Ultralytics (AGPL-3.0) and of every model you use — see `MODELS.md`.
