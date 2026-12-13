# Cameras: every type, and how to connect it to Veero

## The two families (and what really differs)
| | **IP camera** | **Analog camera** (AHD / TVI / CVI, coax cable) |
|---|---|---|
| Signal | digital, over the computer network (cable, PoE or WiFi) | electrical signal on a coax cable |
| Plugs into | the router / a switch / an NVR | a **DVR or XVR**, which turns it into digital video |
| What Veero connects to | **the camera** (one address per camera) | **the DVR / XVR** (one numbered *channel* per camera) |

Picture quality (2 MP, 5 MP, 8 MP), infrared night mode, white-light "torch" and sound exist on both families and **change nothing in how the camera is connected**.
Veero analyses about one picture per second and ignores sound. A high resolution only costs PC power → use the **sub-stream** (the app recommends it, and shrinks any picture wider than `camera.max_width`, 1280 by default).

## In the app: *Add a camera or a DVR / XVR*
| Choose | Fill in | Result |
|---|---|---|
| **DVR / XVR / NVR** | brand, the recorder's IP address, user, password, channels (`1-4`, `1,3,5`, `all 8`), stream | one camera per channel (CAM-01, CAM-02…) |
| **IP camera** | brand, camera IP address, user, password, stream | one camera |
| **Phone** | the address the app shows (IP Webcam, DroidCam), e.g. `192.168.1.25:8080` | one camera |
| **USB or built-in webcam** | 0 (first), 1 (second)… | one camera |
| **Full video address** | the RTSP / HTTP address from the manual | one camera |
| **Video file** | an .mp4 / .avi | try Veero and your models with no camera |
| **Auto-detect** | only the IP address | Veero tries the usual addresses |

Press **Test** before **Add**: it opens the video, tells you the picture size (2 MP, 5 MP…), warns if a heavy stream will slow the PC, and, when it fails, says what to check.
Then press **Connect**. Several cameras appear as tabs above the live view; each zone you draw belongs to the camera on screen. A camera that is off keeps being retried while the others work.

Built-in brands (RTSP): Dahua · Imou · Amcrest · Lorex · CP Plus · Intelbras (DMSS) · Hikvision · HiLook · Annke · Swann · Uniview · Reolink · TP-Link Tapo / VIGI · Axis · Foscam · XMEye / NetSurveillance / no-name DVRs · other (ONVIF, `/stream1`).
Any other camera: use *Full video address* with the address from its manual.

## DVR + DMSS + WiFi: what is right and what is not
* **DMSS is a phone app** (Dahua's, through its cloud). Veero on the PC **does not use DMSS** and does not need it.
  DMSS is still useful to *find* the recorder or camera (its details can show the IP address).
* Veero needs the DVR to be **on the same local network as the PC**: network cable from the DVR to the router (the normal way), or the DVR's own WiFi if it has one.
  The **WiFi password is never typed in Veero**: it only matters for putting the DVR (or the PC) on the network.
* Then Veero talks directly to the DVR, over your network, with its **IP address + user + password + channel number**. Nothing goes through the internet.

### Find the DVR's IP address
1. On the DVR screen: *Main menu → Network → TCP/IP* (name varies), or
2. in your router's list of connected devices, or
3. with the manufacturer's tool (Dahua ConfigTool / SmartPSS, Hikvision SADP), or the phone app.
Give the DVR a **fixed IP** (in the DVR network menu, or a reservation in the router): otherwise its address can change after a power cut and Veero will say "Can't reach".

### Settings to check on the recorder
* **RTSP** enabled (usually on by default, port **554**). Hikvision: if the video does not open, set *Security → RTSP authentication* to *digest/basic*. Reolink: enable RTSP. Tapo: create the *camera account* in the app.
* A user that is allowed to view live video (create a dedicated read-only user for Veero).
* Channel numbers: channel 1 = first camera plugged into the DVR.
* Cameras that only work through a phone app / cloud and have **no RTSP or ONVIF** (some battery and cloud-only models) cannot be used by Veero.

## When the test fails
| Message | Meaning | What to check |
|---|---|---|
| *Can't reach … on port 554* | nothing answers at that address | device on? cable? same network as the PC? IP address right (it may have changed)? port? |
| *answered, but the video did not open* | the device is there but refuses or has no such stream | user name and password · channel number · RTSP enabled · try the other stream (sub / main) |
| *Works. … Very small picture* | the sub-stream is tiny (CIF) | raise the sub-stream resolution in the recorder, or use the main stream |
| *Black-and-white picture* | night / infrared mode | fine for people, vehicles, fire; colour-based cases (vests, dirt) are less reliable at night |

## Many cameras (for example 90)
**Yes, they can all be added**: each recorder is one *DVR / XVR / NVR* entry with its channels (90 cameras = for example six 16-channel or three 32-channel recorders: add each recorder once, with `1-16` or `1-32`).
DMSS is not involved. What you must plan is the **PC**, not the software.

**On screen: the camera wall.** With several cameras the app opens on the **Wall**: pages of 2×2, 3×3, 4×4 or 5×5 cameras, with the < and > buttons to change page.
A tile has a green border when all is well, amber or red when a risk is open (with the risk name and how long it has lasted), and "OFFLINE" when the camera cannot be read.
**Risks only** shows just the cameras that have an open risk: with 90 cameras this is the view to leave on. **Click a tile** to open that camera big (that is also where you draw zones); **Wall / Single** switches back and forth.
Faces are pixelated on every tile.

**How the PC copes.** The AI looks at one picture at a time. With few cameras each is analysed every second. With many, Veero **automatically analyses each camera less often** instead of overloading the PC
(the line above the wall says, for example, *Each camera is analysed every 6 s*), keeps the stream of cameras that are not on screen flowing without turning every frame into a picture, and opens all cameras at start-up in parallel.
Fire, smoke and falls are slower to confirm when the interval is long, so measure before you decide:

```
python tools/benchmark.py --cameras 90
```
It times one picture with *your* models on *this* PC and prints how many cameras fit at 1, 2, 5 and 10 seconds. As an illustration only: if one picture takes 50 ms, about 90 cameras fit at one analysis every 6 s; 16 cameras fit at every second.
A PC with an NVIDIA graphics card is much faster for the AI part. Video decoding comes on top and grows with the number of streams.

**Rules of thumb for a big installation**
* Use the **sub-stream** of every channel, and lower its frame rate in the recorder (5 to 8 images per second is plenty): this cuts decoding and network load a lot.
* **Network**: a sub-stream is typically a few hundred kbit/s, so 90 streams are tens of Mbit/s: fine on a wired gigabit network, not on WiFi. Put the PC on the cable.
* **Recorders limit how many streams they send at once.** If some channels keep dropping, check the recorder's limit and lower the number of simultaneous connections (other apps, DMSS on phones) or the frame rate.
* **More than one PC**: for a big company, one PC per building or per group of recorders is the supported way, each with **its own site ID** (create one site per PC in the platform, for example "Plant – Block A", "Plant – Block B"). The platform then shows all of them.
* Start with the cameras that matter most (production, storage, exits, loading), check the false alarms, then add more.

## How many cameras per PC? (short answer)
Start with 4 on an ordinary PC and watch the CPU; use `tools/benchmark.py` to know the real number for your PC and your models.

## Passwords
The camera list never shows passwords. They are saved on **this PC only** (`%APPDATA%\Veero\settings.json`) and never sent to the platform.

## Without the window (config.yaml, command line)
See `config.sites.example.yaml`: `cameras:` accepts `brand + host + channel`, a `url`, or a `source` (phone address, webcam number, video file); each zone has a `camera:`.
