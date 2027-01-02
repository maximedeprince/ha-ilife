# ILIFE Vacuum for Home Assistant

[![hacs_badge](https://img.shields.io/badge/HACS-Default-41BDF5.svg)](https://github.com/hacs/integration)
[![GitHub release](https://img.shields.io/github/v/release/maximedeprince/ha-ilife)](https://github.com/maximedeprince/ha-ilife/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Custom Home Assistant integration for ILIFE robot vacuums.

- **ILIFEHOME** app (Alibaba IoT / 3irobotix cloud) — talks to the cloud API
  directly, no Tuya, no MQTT broker to set up. Tested with the **ILIFE V3x**,
  **V80 Pro**, **W450** and **ZACO A9s Pro**.
- **ILIFE Clean** app (Tuya cloud) — used by newer models. The T20s pairs
  via a `SmartLife-XXXX` Wi-Fi hotspot and the app itself documents linking
  through the Smart Life/Tuya ecosystem. Tested with the **ILIFE T20s**, the
  **T10s**, the **A30 Pro**, the **A12 Pro** and the **V20**, all with the map
  of their last clean.

<p align="center">
  <img src="docs/screenshot-1.png" width="300" alt="Card — status, map and controls">
  &nbsp;&nbsp;
  <img src="docs/screenshot-2.png" width="300" alt="Card — schedules and clickable history">
</p>

> Tested with the **ILIFE V3x** on the **ILIFEHOME** app, **EU** region.
> Other 3irobotix‑based ILIFE models likely work — **testers welcome** (see below).

## Whitelabels (multi-brand)

ILIFE ships several rebranded apps on the **same** Alibaba Living Link platform (same
login handshake, endpoints and device logic) — they differ only in a small tenant
profile. The integration supports these via **brand profiles** (`brands.py`), chosen
in the config flow:

| Brand | App / package | IoT appKey | Default region |
|-------|---------------|-----------|----------------|
| `ilife` | ILIFE (`com.ilife.home.global`) | 29416808 | eu |
| `ava`   | AVA PRO MAX (`com.robot.ava`)   | 33417005 | us |
| `zaco`  | ZACO Home (`com.zaco.home.robot`) | 28416395 | eu |

Adding a brand = one entry in `brands.py` (its API-Gateway appKey/appSecret, OpenAccount
appID/appVersion and default region) + it appears in the setup dropdown automatically.
The AVA profile was validated end-to-end against the live us-east-1 cloud. The ZACO
profile's secret comes from [ha-zaco-vacuum](https://github.com/eXaminator/ha-zaco-vacuum)
and is accepted by Aliyun's API gateway; it has not been tried with a ZACO account
yet ([#14](https://github.com/maximedeprince/ha-ilife/issues/14)) — reports welcome.

All of those fields except the **appSecret** are sent in the clear and can be read off a
single captured request. Some apps carry the appSecret in their Java code (ILIFE, ZACO);
others leave it to Alibaba's SecurityGuard native library (AVA), and then it has to be
lifted from the running app.
**[How to recover a whitelabel's app secret](docs/whitelabel-appsecret-extraction.md)** is
the full recipe: a Frida signing oracle, a memory sweep and offline HMAC validation. Bring
back the four fields and the brand ships.

## Features — ILIFEHOME backend

- 🧹 Full vacuum entity: start / pause / stop / return to dock / locate
- 🌀 Suction (Gentle → Max) and 💧 water level, 🧭 cleaning mode (S‑shape / Auto)
- 🟫 Carpet‑recognition switch, 🎮 directional remote buttons, 🗑️ empty bin
- 📅 Per‑day schedules (enable + time)
- 🔋 Battery, brushes and filter wear, last clean, connectivity (online/offline)
- 🗺️ Live map camera + **clickable cleaning history with the day's map**
- 🏠 Saved map with **rooms**, **room / zone cleaning** and **go to point** on models with a saved map (ILIFE A10 / L100, AVA PRO MAX… — see below)
- 🖼️ Each cleaning is archived as a tiny PNG in `www/ilife_maps/`
- 🧩 Bundled **ILIFE Vacuum Card** — added from the UI, **responsive** (2 columns on desktop, 1 on mobile), English + French + Polish
- 👥 Multiple vacuums and multiple accounts supported
- 🧾 **Download diagnostics** (credentials redacted) and 🗑️ **remove old / replaced devices** from the UI

## Features — ILIFE Clean backend

- 🧹 Full vacuum entity: start / pause / stop / return to dock / locate / suction
- 🔋 Battery, current cleaning area/time, connectivity (online/offline), and a
  **problem** sensor naming the fault ("stuck", "dust bin missing"…)
- 🧭 Cleaning mode and water level selects, if supported by the device — including
  the *off* and *max* values the app offers
- 🪥 Side brush, main brush and filter life in %, with reset buttons
- 🔀 Do not disturb, resume after charging, auto-empty, carpet boost, Y-shaped
  mopping, cleaning efficiency and voice volume, where the model has them
- 🗺️ Map camera on laser models — see [The map on ILIFE Clean](#the-map-on-ilife-clean)
- 🏠 On models that keep rooms (confirmed on the A30 Pro): **room names from the
  app**, **cleaning selected rooms** once or twice, the app's **cleaning programs**
  (standard / plan 1 / plan 2), its **schedules** (view, edit, add, delete) and a
  **cleaning history** with each clean's area, duration and map — see
  [Rooms, programs and schedules](#rooms-programs-and-schedules-ilife-clean)
- 📊 Lifetime totals (area, time, number of cleanings) where the device reports them
- 📉 Paced to stay well inside the free Tuya Trial Edition's monthly API quota — see
  [Tuya API quota](#tuya-api-quota)

Everything above is derived from the device's own live `/specifications` response, so
each model gets exactly the controls it advertises and nothing it does not. Only
devices Tuya files under the **robot vacuum** category are set up — the rest of the
linked Tuya account (lamps, plugs, cameras…) is left alone.

Two things worth knowing about how these robots take orders:

- **Start means "clean the place."** It asks for the full-clean mode, the run flag and
  the pause flag in a single instruction, because ILIFE firmware ignores the run flag
  on its own. Pressing start on a *paused* vacuum resumes it instead of restarting.
- **The Cleaning mode select is a command, not a setting.** Choosing *zone*, *spot* or
  *edge* tells the robot to go and do that now — it is how you ask for anything other
  than a full clean. It is sent the way Start is, with the run and pause flags, since
  some models (A30 Pro) ignore a mode written on its own; choosing the dock value
  sends the robot home, like Return to base.

## Installation (HACS)

1. HACS → search **ILIFE Vacuum** → **Download** (or add this repo as a custom repository, type *Integration*).
2. Restart Home Assistant.
3. **Settings → Devices & Services → Add Integration → ILIFE Vacuum**.
4. Choose **ILIFEHOME** or **ILIFE Clean** and follow that backend's form.

## The card — add it from the UI

Edit a dashboard → **Add card** → search **ILIFE Vacuum Card** → pick your vacuum
in the visual editor. Everything else (map, sensors, schedules…) is detected
automatically. No YAML needed.

The card shows the sections its entities exist for. On the **ILIFE Clean** backend,
the rooms, the schedule editor and the cleaning history appear on models that report
them (see [Rooms, programs and schedules](#rooms-programs-and-schedules-ilife-clean)),
and the map tile says *No map yet* until the camera has one — see
[The map on ILIFE Clean](#the-map-on-ilife-clean).

Each section can also be hidden from the visual editor or in YAML (`show_map`,
`show_rooms`, `show_overview`, `show_settings`, `show_schedules`, `show_history`,
all `true` by default). For example, to keep day-to-day controls and stats without
exposing settings on a shared dashboard:

```yaml
type: custom:ilife-vacuum-card
entity: vacuum.my_vacuum
show_settings: false
```

The card is registered automatically for storage‑mode dashboards. For
**YAML‑mode** dashboards, add the resource manually:

```yaml
- url: /ilife_cards/ilife-vacuum-card.js
  type: module
```

## ILIFE Clean setup

ILIFE Clean vacuums run on Tuya's white-label IoT cloud. Tuya only allows
password login from its own first-party apps (Tuya Smart / Smart Life) — an
OEM app account like ILIFE Clean's can't be logged into directly. Instead you
authorize your ILIFE Clean account into your **own free Tuya Cloud Project**,
the same one-time step used by other Tuya-based integrations (e.g.
`tuya-local`/`localtuya`) for OEM apps:

1. Create a free account at [iot.tuya.com](https://iot.tuya.com) and go to
   **Cloud → Development → Create Cloud Project**. Development method:
   **Smart Home**. Pick the data center matching your account's region — all
   seven Tuya data centers are supported (Central Europe, Western Europe,
   Western America, Eastern America, China, India, Singapore). **Note the one you
   picked**: a Cloud Project is only reachable on its own data center, and
   choosing the wrong one here is the most common cause of setup failing.
   Several countries (France among them) can be on *either* European data
   center, so if Central Europe fails, try Western Europe.
2. Subscribe the project to the **IoT Core** / **Authorization** / **Smart
   Home Basic Service** API groups (Tuya prompts for this during project
   creation, free tier). If you want the map and the cleaning history, also
   authorize the **Sweeping Robot Open Service** under the project's **Service
   API** tab — it is free, it is not subscribed by default, and the maps live
   behind it. Everything else works without it. On the authorization page, the
   **data center selector** at the top right must show your project's data
   center: if your project is listed greyed out there, or the map API later
   answers that you have no project authorized, revoke the service, select your
   project's data center and authorize it again
   ([#30](https://github.com/maximedeprince/ha-ilife/issues/30)).
3. On the project's **Overview** tab, copy the **Access ID (Client ID)** and
   **Access Secret (Client Secret)**.
4. **Move the vacuum to the Tuya Smart app.** The ILIFE Clean app has no
   account-authorization scanner — only the device-pairing one on its splash
   screen, which rejects the linking QR code ("QR code expired"). So install
   [**Tuya Smart**](https://play.google.com/store/apps/details?id=com.tuya.smart)
   (or **Smart Life**), sign in with a Tuya account in the same region as your
   Cloud Project, **remove the vacuum from ILIFE Clean** (a Tuya device belongs
   to one account at a time) and add it in Tuya Smart instead.

   If pairing stalls at *"connecting to router"*, see
   [Pairing the vacuum in Tuya Smart](#pairing-the-vacuum-in-tuya-smart) below —
   that step trips up most people and the fix is on the Wi-Fi side.
5. Go to the project's **Devices** tab → **Link App Account** → **Add App
   Account**, and scan the QR code **from inside Tuya Smart** (home screen ⊕ →
   **Scan**, or **Me →** scan icon). Once linked, copy the **UID** shown in
   that list.
6. In Home Assistant: **Settings → Devices & Services → Add Integration →
   ILIFE Vacuum → ILIFE Clean**, and enter the Access ID, Access Secret, UID
   and data center from steps 3–5.

> **If setup fails**, the integration now logs the exact reason Tuya gave.
> Check **Settings → System → Logs** for a `custom_components.ilife` line — it
> names the error code and what to fix. Three causes cover most failures:
>
> - a **data center mismatch** between the Cloud Project and the one selected
>   in Home Assistant;
> - an **out-of-sync host clock** (error `1013`, *"request time is invalid"*) —
>   Tuya signs every request with the current time and allows only a few
>   minutes of drift, so the log line tells you exactly how far off your Home
>   Assistant host is and you fix it with NTP on the host;
> - an **expired Tuya trial** (error `28841002`, *"your subscription to cloud
>   development plan has expired"*). Tuya's Trial Edition is free but
>   time-limited. Renewing costs nothing: on iot.tuya.com go to **Cloud → Cloud
>   Services → IoT Core**, renew the trial, then re-authorize it for your
>   project under its **Service API** tab. Expect to repeat this whenever the
>   trial period lapses — it is a Tuya platform policy, nothing to do with this
>   integration.

> **Already using the official Tuya integration?** That's fine — the two can
> share the same devices. A Tuya account can be linked to several Cloud
> Projects, and each integration talks to its own. You will simply see the
> vacuum twice in Home Assistant; disable whichever set of entities you don't
> want.

> **Fully local?** This integration goes through Tuya's cloud, so it stops when
> the vacuum or Home Assistant has no internet. Start, stop, return to the dock
> and the other data points can also be driven over the local network with
> [tuya-local](https://github.com/make-all/tuya-local), which makes no cloud call
> at all ([#33](https://github.com/maximedeprince/ha-ilife/issues/33)). The two
> can run side by side; the maps and the cleaning history exist only in Tuya's
> cloud.

### Tuya API quota

Every call the integration makes counts against your Cloud Project's quota. The
free Trial Edition allows about **26,000 calls a month** and does not let you go
over: once they are spent, Tuya blocks the project until the quota refreshes at
the start of its next monthly cycle (error `28841004`, *"Your quota of Trial
Edition is used up"*), and the vacuum is unavailable until then.

Up to 0.7.1 the integration read the status every 30 seconds, with the
properties, the stored-map list and the map on top: about 4,000 calls a day, so
the month's allowance was gone in about a week
([#32](https://github.com/maximedeprince/ha-ilife/issues/32)). Since 0.8.0 the
pace follows what the vacuum is doing:

| What | How often |
|---|---|
| Status, while cleaning or returning to the dock | every 30 s |
| Status, for 3 minutes after a command from Home Assistant | every 30 s |
| Status, docked or idle | every 5 min, times the number of vacuums on the project |
| Room names and schedules | hourly, and right after a change made from Home Assistant |
| Cleaning history and map | every 6 h, and a few times right after a run |
| Live map (no ILIFE model fills it so far) | 3 tries per run |

That is about 450 calls a day for a vacuum that cleans for an hour, some 14,000
a month. The other side of it: a clean started from the app or by a schedule
shows up in Home Assistant within 5 minutes rather than 30 seconds (anything
started from Home Assistant is followed at once). The diagnostics file shows the
calls actually made (`tuya_api_usage`), and iot.tuya.com shows the project's
usage under **Cloud → Cloud Services → IoT Core**. Anything else using the same
Cloud Project spends the same quota.

If the quota runs out anyway, a notice appears under **Settings → System →
Repairs**. The integration then tries once an hour, and the notice goes away by
itself once the calls go through again.

### Pairing the vacuum in Tuya Smart

Step 4 is where most setups get stuck, and the failure always looks the same:
the app sits on *"connecting to router"* until it times out. That message means
the robot never joined your Wi-Fi at all — so the fix is on the Wi-Fi side, not
in Home Assistant.

**Read the LED first.** It tells you which pairing mode the robot is actually
in:

| LED | Mode | How it works |
| --- | --- | --- |
| fast blink, ~2×/second | **EZ / SmartConfig** | the phone broadcasts your Wi-Fi credentials over UDP and hopes the robot hears them — silently defeated by mesh backhaul, AP isolation or multicast filtering |
| slow blink, ~1 every 2–3 s | **AP / hotspot** | the robot raises a `SmartLife-XXXX` hotspot, your phone joins it and hands the credentials over directly — no broadcast, far more reliable |

**Selecting "AP mode" in Tuya Smart does not switch the robot.** You have to put
the robot into it yourself: reset it once (LED blinks fast), then hold the same
button again until the blink visibly *slows down*. Only then, in Tuya Smart, use
**Add device →** pick the robot vacuum manually **→ "Other mode" / AP Mode**,
and join `SmartLife-XXXX` from your phone's Wi-Fi settings when prompted.

On Android, also **turn mobile data off** while pairing in AP mode — the robot's
hotspot has no internet and the phone will quietly switch away from it — and
grant Tuya Smart the **Location** and **Nearby devices** permissions.

**If AP mode stalls too, the router is refusing the robot.** Tuya Wi-Fi modules
are picky in ways that stay invisible unless you go looking:

- **WPA3, or WPA2/WPA3 mixed mode** — they only speak WPA/WPA2-PSK. Set the
  2.4 GHz SSID to **WPA2-PSK (AES)** for pairing. Likewise **PMF / 802.11w**
  must be *optional* or *disabled*, never *required*.
- **Channel** — pin the 2.4 GHz channel to **1, 6 or 11**. Tuya modules
  frequently ignore channels 12–13, which European routers pick on "auto".
- **2.4 GHz only** — split the bands if your router merges them under one SSID,
  and keep the phone on that same network.
- **AP/client isolation off**, and pair against the main SSID, not a guest
  network.
- **Plain ASCII SSID and password**, no spaces or special characters, and the
  SSID not hidden.

**One diagnostic worth doing:** watch your router's DHCP client list during a
pairing attempt. If the robot appears there even briefly, it *did* associate and
the problem is on the way out to Tuya's cloud (DNS filtering, IoT VLAN,
firewall) — a different fix entirely. If it never appears, it never associated,
and the list above is where to look.

## The map on ILIFE Clean

Tuya does publish a map for these vacuums, but not through the API the rest of
the integration uses. It lives behind a separate service, in a binary format, and
only the laser-navigation models produce one at all. That combination is why this
was documented as impossible for a while: on a model with no laser there is
genuinely nothing to fetch, and on one with a laser the fetch fails silently
unless the Cloud Project is authorized for it.

**What it needs:**

1. A model that stores a map. Confirmed on the **ILIFE V20** (contributed and
   tested in [#28](https://github.com/maximedeprince/ha-ilife/issues/28)), the
   **ILIFE A30 Pro**, the **ILIFE A12 Pro**
   ([#51](https://github.com/maximedeprince/ha-ilife/issues/51)), the **ILIFE T10s**
   ([#56](https://github.com/maximedeprince/ha-ilife/pull/56)) and the **ILIFE T20s**
   ([#24](https://github.com/maximedeprince/ha-ilife/issues/24)).
2. The **Sweeping Robot Open Service** authorized on your Tuya Cloud Project
   (**Cloud → your project → Service API → Go to Authorize**). Free, and not
   enabled by default. That is the name the Tuya console lists it under; earlier
   versions of this README called it *Robot Vacuum Open APIs*.

With both, you get a `camera.<vacuum>_map` entity: rooms in colour with their
names and areas, the cleaning path (runs solid, legs travelled without cleaning
faint), the dock, the robot, virtual walls and no-go zones. The card picks it up
on its own.

**The map is the last clean's, not a live one.** On every confirmed model the
realtime-map endpoint stays empty during a run, and the robot stores its map once
the run is over; the integration then falls back to that stored map. In practice:
during a clean the camera shows the previous floor plan without a path (the card
says *Floor plan*), and the finished run with its path appears within a minute or
so of the robot docking. The live path and position go to the app over Tuya's
peer-to-peer channel only — on the A30 Pro the device log on iot.tuya.com shows no
`path_data` report at any point of a run, even with the app open and requesting
it — so no cloud integration can draw them. If your model does fill the realtime
endpoint, the camera uses it and follows the run; please say so in an issue.

**If the map stays unavailable**, the first failure is logged as a warning that
says why — look in the Home Assistant log, since an unavailable entity shows no
attributes (once a map has been shown, a later failure also lands in the camera's
`map_last_error` attribute). `1106` or `28841101` there means the Sweeping Robot
service is not authorized — that is step 2 above. "Tuya returned no map for this
device" means the authorization is fine and this model has neither a realtime nor
a stored map; the integration then backs off rather than polling a map that is
never coming. "Downloaded but could not be decoded" means the map arrived in a
shape the decoder does not know: please open an issue with the diagnostics file,
which describes the map file without including the floor plan.

## Saved map, rooms and zones (ILIFEHOME)

Brands (`brands.py`) say how to reach the cloud; **map protocols** (`protocols.py`)
say how a *model* reports its map and which map commands it accepts. The protocol
comes from the device's productKey, with the `mapType` table the ILIFEHOME app and
its rebrands ship (`over_sea_robot.json`, `zaco_robot.json`, …), so it does not
depend on the brand:

| Protocol | App `mapType` | Models | Map |
|---|---|---|---|
| `slam_x9` | 3 | ILIFE A10 / A10s / A10 White / L100, X900 / X910, ZACO A10, AVA PRO MAX | saved map with rooms, room / zone clean, go to point |
| `w450` | 4 | W400 / W450 / W455, ZACO W450 | the whole current clean, path and dock, drawn as the app does; history thumbnails |
| `x801` | 2 | A9s Pro, ZACO A9s Pro, X801 | the whole current / last clean (cleaned area, obstacles, robot and dock), kept once docked |
| `realtime` | 1 | V3x, V5x, V80 Pro, A4s Pro, A8 / A80, A9 / A9s, B5 Max… | live cleaning map, as before |

A model missing from the table is classified from the properties it reports.

On `slam_x9` models the map camera draws the **selected saved map** with its rooms
coloured (names as in the app), the area cleaned so far, the path, the robot and the
dock. The vacuum's `rooms` attribute (`{room id: name}`) drives the card's *Rooms*
chips, like on ILIFE Clean. Room ids are bits (1, 2, 4, 8…), as the robot itself
encodes a multi-room selection. If the robot is busy, it is put on standby first, as
the app does.

```yaml
action: ilife.clean_rooms
target: { entity_id: vacuum.ava_pro_max }
data: { rooms: [1, "Kitchen"], passes: 1 }   # names as in the app, or room ids

action: ilife.clean_zone                      # one rectangle per command
target: { entity_id: vacuum.ava_pro_max }
data: { zone: [-52, 31, 76, 159], passes: 1 } # [x1, y1, x2, y2], map coordinates

action: ilife.go_to
target: { entity_id: vacuum.ava_pro_max }
data: { x: 27, y: 113 }
```

On Home Assistant releases with area cleaning (`vacuum.clean_area`), each room is
also offered as a segment (grouped by map name): link the rooms to your Home Assistant
areas once in the vacuum's settings, then clean an area from the vacuum dialog, a
voice assistant or `vacuum.clean_area`. Mapping the home again in the app raises a
repair to re-link the rooms.

`vacuum.send_command` takes the same commands, also under the names map cards send
(`app_segment_clean`, `app_zoned_clean`, `app_goto_target`). The map camera publishes
`calibration_points` and `rooms` (with pixel positions), so
[xiaomi-vacuum-map-card](https://github.com/PiotrMachowski/lovelace-xiaomi-vacuum-map-card)
can draw zones and send the robot somewhere on the map:

```yaml
type: custom:xiaomi-vacuum-map-card
entity: vacuum.ava_pro_max
map_source:
  camera: camera.ava_pro_max_map
calibration_source:
  camera: true
map_modes:
  - template: vacuum_clean_zone
    max_selections: 1
  - template: vacuum_goto
```

Checked against an AVA PRO MAX (map, rooms and the zone bytes its app sends), and
against the saved map of an ILIFE L100 (the diagnostics file of
[#4](https://github.com/maximedeprince/ha-ilife/issues/4)), which decodes into its
three rooms. A model without a saved map shows its last clean's live map, as
before. ILIFE A10 / L100 owners, please report how the commands go. Not available yet: virtual walls and
no-go zones, and switching between saved maps (the app's selected map is used).

On the **W450 family** (floor washers), polling only ever sees a few of the robot's
map posts, so the map is rebuilt, as the app does, from the cloud's history of the
current clean's posts (`RealTimeMap` and `RealMapRoadData`): read once when a clean
starts, then only the new posts while the robot is out, and nothing while it is docked
apart from a check every 30 minutes. The camera keeps the last clean once the robot is
back, and the cleaning history shows each clean's map. Contributed and checked on a
real W450 by [@p1ne](https://github.com/p1ne) ([#40](https://github.com/maximedeprince/ha-ilife/pull/40)).

On the **X801 family** (A9s Pro, ZACO A9s Pro, X801), the map is likewise rebuilt from
the `RealTimeMap` timeline, with its own cell types (cleaned track, outline and dock)
kept once the robot is docked and after a restart. Contributed and checked on a real
ZACO A9s Pro by [@wgorzawski](https://github.com/wgorzawski) ([#47](https://github.com/maximedeprince/ha-ilife/pull/47)).

## Rooms, programs and schedules (ILIFE Clean)

Laser models that keep rooms store them in product data points outside the
standard instruction set, which the integration reads and writes through Tuya's
thing-model API. Worked out on the **A30 Pro** against its app and Tuya's device
log; other models get the features only if they report the same data points.

- **Room names** come from the app (`MapRoomInfo…`): the map, the card and the
  vacuum's `rooms` attribute use them. Renaming a room in the app shows up within
  five minutes. Until a room is renamed, the app reports no names at all: the rooms
  then come from the map, as the app numbers them (`Room 1`, `Room 2`…; `"Room1"`,
  as the app writes it, works too).
- **Cleaning selected rooms** — the card's *Rooms* chips, or:

  ```yaml
  action: ilife.clean_rooms
  target:
    entity_id: vacuum.my_vacuum
  data:
    rooms: ["Kitchen", "Hall"]   # names as in the app, or room numbers
    passes: 2                    # 1, or 2 for a second, crosswise pass
  ```

- **Cleaning program** — the *Cleaning program* select (standard / plan 1 /
  plan 2) sets what the next start runs, as the app does. The plans themselves
  (per-room order, suction, water, passes) are edited in the app.
- **Schedules** — the card lists the app's schedules and edits them (time, days,
  whole home or rooms, 1-3 cycles, on/off), adds and deletes them. Also as
  actions, `ilife.set_schedule` (leave `slot` out to add one) and
  `ilife.delete_schedule`. A schedule's cleaning program is kept as the app set it.
- **History** — the ten most recent cleans, each with its start time, area,
  duration and map, from the maps the robot stores after every run.

**Not available:** zone and spot cleaning and editing walls or no-go zones (they
need drawing on the map; use the app), and the live path on models that do not
publish a realtime map (see above).

## 🙏 Help wanted — testers for other ILIFE models

The code is written to be generic, so other 3irobotix‑based ILIFE vacuums have a
good chance of working. If you own a **different model**, please try it and
[open an issue](https://github.com/maximedeprince/ha-ilife/issues/new/choose)
with your model, **debug logs** and the **diagnostics file** (see below) — that's
what lets me add support. For a **blank or wrong map**, the diagnostics file is
the key: it lists the map fields your model actually reports, with their sizes
and headers, and what the decoder made of them.

Some robots shown in ILIFE Home, and other brands' apps, are on **3irobotix's own
AIoT cloud** rather than on Alibaba's or Tuya's (the ILIFE T60s, the 3i P10 Ultra:
[#26](https://github.com/maximedeprince/ha-ilife/issues/26),
[#37](https://github.com/maximedeprince/ha-ilife/issues/37)). That cloud is not
supported yet. [`tools/aiot_probe.py`](tools/aiot_probe.py) logs in to it from your
own account and lists what a backend would need, masking everything private.

## Troubleshooting — debug logs

Add this to `configuration.yaml`, restart, reproduce the issue, then copy the
`custom_components.ilife` lines from **Settings → System → Logs**:

```yaml
logger:
  default: info
  logs:
    custom_components.ilife: debug
```

### Diagnostics file

For map or model‑specific problems, the fastest way to help is the diagnostics
file. Go to **Settings → Devices & Services → ILIFE Vacuum → ⋮ → Download
diagnostics** (there is also a per‑device button). It contains the raw property
payload each vacuum reports, with your email, password, device IDs and the
robot's network addresses **redacted**. On ILIFEHOME the maps' bodies and the
room names are left out too — their sizes and the map header stay, which is
what tells a map the decoder cannot read from one it draws wrong. Attach it to
the issue.

On ILIFE Clean it also probes the map API and reports what came back: whether the
map arrived, its header, and what the decoder made of it — the room count and
areas, not the rooms' names, and never the map itself. Your floor plan stays on
your machine, so the file is safe to post publicly.

### Removing an old device

Replaced or sold a vacuum? Once it is gone from your ILIFE account, open the
device page → **⋮ → Delete**. Devices that are still on the account cannot be
removed this way (they would just come back on the next refresh).

## Notes

- Credentials are stored by Home Assistant in the config entry; they are never
  written to logs. ILIFEHOME's shared API keys are baked in (identical for
  all ILIFE users) — no personal secret is included in this repository.
- This is an unofficial integration, not affiliated with ILIFE, 3irobotix or Tuya.

## License

MIT — see [LICENSE](LICENSE).
