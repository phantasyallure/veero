# Detection models — what works now, and how to add the rest

Veero's decision engine (alerts, escalation, reports) is ready for every risk type. **What the camera can actually recognise depends on the models loaded.**
The app ships with one general model (`yolo11n.pt`). Everything else is a model you add.

## 1. Works today, with no extra model
| Risk | Rule | Notes |
|---|---|---|
| `restricted` | a person stands in a zone you drew as forbidden / dangerous | draw the zone, tick *restricted* |
| `fall` | a person lies on the ground (very wide, flat box) | can trigger on someone crouching or bending for a long time: raise `thresholds.risk.fall.confirm` |
| `vehicle` | a person gets too close to a vehicle (`car, truck, bus, motorcycle, forklift`) | the stock model does **not** know "forklift"; trucks and cars work. For forklifts add a model that has that class |
| `exit_blocked` | an obstacle (chair, box-like object, bike…) stays in front of an emergency exit or extinguisher for 30 s | draw a small zone in front of the exit |
| `foreign` | a forbidden object (phone, bottle, cup, scissors, remote) inside a food / production zone | edit `forbidden_classes` for your site; a zone can override it |

## 2. Needs a model trained for it
Fire and smoke, missing PPE (helmet, vest, gloves, goggles, harness), spills, dirt near product, missing hairnet / gloves, pests, product on the floor,
cross-contamination, cold-chain doors… The general model has no such classes: without a model for them, those risks **cannot** be detected, and the app greys them out
in the zone dialog.

## 3. Add a model (5 minutes)
1. Put the file in the `models` folder next to `Veero.exe` (or next to `run.py`), e.g. `models/ppe.pt`.
2. Find out its class names: `python tools/try_models.py --source some_photo.jpg` prints them.
3. In `config.yaml` (next to the exe), list it and **map its class names to Veero risk types**:
```yaml
detectors:
  - name: ppe
    weights: ppe.pt
    confidence: 0.5
    map: {NO-Hardhat: no_ppe, NO-Safety Vest: no_ppe, NO-Mask: hygiene_ppe}
  - name: fire-smoke
    weights: fire_smoke.pt
    confidence: 0.5
    map: {fire: fire, smoke: smoke}
```
4. Restart the app. The zone dialog now offers those risks (no longer greyed out). Tick them for the zones where they matter.
5. Class names are **case-sensitive**. Map the *violation* classes ("NO-Hardhat"), not the "Hardhat" ones.

Only the classes you list in `map:` become risks; the rest of the model's classes are ignored.
Risk types you can map to: `fire smoke no_ppe fall spill exit_blocked restricted vehicle height smoking dirt foreign hygiene_ppe floor_product pest cross cold_chain waste surface`.

## 4. Where to get models
* **Public datasets and models**: Roboflow Universe and Hugging Face have many ready-made YOLO models and datasets — search for *PPE*, *construction site safety*, *fire smoke*, *spill*, *rodent*, *hairnet*.
  The common "Construction Site Safety" PPE dataset uses the classes `Hardhat, NO-Hardhat, Safety Vest, NO-Safety Vest, Mask, NO-Mask, Person, Safety Cone, machinery, vehicle`.
* **Train your own** on the client's own camera pictures — this is what makes the difference between a demo and something a manager trusts:
  1. Save 300–1000 pictures per situation from the real camera (day / night / different workers), including many pictures where nothing is wrong.
  2. Label them (Roboflow, CVAT or Label Studio — free tiers exist), export in *YOLO* format.
  3. Train: `pip install ultralytics` then `yolo detect train data=data.yaml model=yolo11n.pt epochs=100 imgsz=640`. The result is `runs/detect/train/weights/best.pt`.
* Quote no accuracy figure to a client before you have measured it on **their** camera.

## 5. Test before you trust (very important)
Public models are less accurate on "something is missing" classes than on "something is there" classes (a public PPE project reports roughly 0.58 mAP for *NO-Hardhat* versus 0.77 for *Person*).
Before installing at a client:
1. `python tools/try_models.py --source video.mp4 --every 15` on 10 minutes of normal activity. Every alert on a quiet scene is a false alarm.
2. Count them. If there are more than a couple per hour, raise `confidence`, raise `thresholds.risk.<type>.confirm` (the risk must stay visible longer), move the camera, or train on that site's pictures.
3. Do the opposite test: put the real danger in front of the camera (a safe fire simulation, someone without the helmet) and check it is caught.

## 6. Limits you must tell the client
* Veero is an **aid to prevention**. It does not replace certified fire-detection and alarm systems, the HSE or quality manager, or the legal inspections.
* Camera AI misses things and raises false alarms; a camera sees only what is in its view and light.
* Faces are always pixelated in the live view and nothing but numbers and events leaves the computer, but the client must still inform employees and visitors that cameras are in use (Algeria: law 18-07 on personal data).

## 7. Licences — read before you sell
* **Ultralytics YOLO** (the code that runs the models) is under **AGPL-3.0**. If you distribute software that includes it to clients, either comply with the AGPL
  (publish the corresponding source to those users) or buy an **Ultralytics Enterprise licence**. Decide this *before* the first paid installation.
* **Each model and dataset has its own licence** (some are CC BY 4.0: attribution required; some forbid commercial use). Check it for every model you add.
