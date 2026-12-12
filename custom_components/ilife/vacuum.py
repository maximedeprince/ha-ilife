"""ILIFE vacuum entity (ILIFEHOME) and ILIFE Clean (Tuya) vacuum entity."""
from __future__ import annotations

import asyncio

import voluptuous as vol

from homeassistant.components.vacuum import (
    StateVacuumEntity,
    VacuumActivity,
    VacuumEntityFeature,
)
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv, entity_platform

from .api import ILifeError, ILifeOfflineError
from .const import (
    BACKEND_ILIFE_CLEAN,
    BUSY_MODES,
    CLEANING_MODES,
    DOCKED_MODES,
    DOMAIN,
    FAN_POWER_LEVELS,
    MAX_MODE_LEVELS,
    PAUSED_MODES,
    RETURNING_MODES,
    SUCTION_LEVELS,
    TUYA_DP_FAULT,
    TUYA_DP_LOCATE,
    TUYA_DP_MODE,
    TUYA_DP_PAUSE,
    TUYA_DP_POWER_GO,
    TUYA_DP_STATUS,
    TUYA_DP_SUCTION,
    TUYA_DP_SWITCH,
    TUYA_DP_TOTAL_CLEAN_AREA,
    TUYA_DP_TOTAL_CLEAN_COUNT,
    TUYA_DP_TOTAL_CLEAN_TIME,
    TUYA_MODE_FULL_CLEAN,
    TUYA_STATUS_CLEANING,
    TUYA_STATUS_DOCKED,
    TUYA_STATUS_IDLE,
    TUYA_STATUS_PAUSED,
    TUYA_STATUS_RETURNING,
    fan_power_label,
    max_mode_label,
    pack_vws,
    suction_label,
)
from .entity import ILifeEntity
from .protocols import MapProtocol, detect
from .tuya_api import TuyaError, TuyaOfflineError

# Home Assistant's own room cleaning (vacuum.clean_area: the robot's segments mapped to
# HA areas, offered in the vacuum dialog) — only on releases that have it.
CLEAN_AREA = getattr(VacuumEntityFeature, "CLEAN_AREA", None)
try:
    from homeassistant.components.vacuum import Segment
except ImportError:  # older Home Assistant
    Segment = None
from .tuya_dynamic import (
    command_for,
    enum_command,
    merge_commands,
    return_commands,
    run_flag,
    unpause_flag,
)
from .tuya_entity import TuyaEntity
from .tuya_rooms import CLEAN_ROOMS_CODE, MAX_PASSES, clean_rooms_value
from .tuya_schedule import (
    EMPTY_SLOT,
    MAX_CYCLES,
    SCHEDULE_CODES,
    build_schedule,
    parse_schedule,
)


SERVICE_CLEAN_ROOMS = "clean_rooms"
CLEAN_ROOMS_SCHEMA = {
    vol.Required("rooms"): vol.All(cv.ensure_list, [vol.Any(vol.Coerce(int), cv.string)]),
    vol.Optional("passes", default=1): vol.All(vol.Coerce(int), vol.Range(1, MAX_PASSES)),
}
SERVICE_CLEAN_ZONE = "clean_zone"
# Map coordinates travel as signed 16-bit integers (map_x9.encode_rect / encode_point).
MAP_COORD_MIN, MAP_COORD_MAX = -32768, 32767
_MAP_COORD = vol.All(vol.Coerce(float), vol.Range(MAP_COORD_MIN, MAP_COORD_MAX))
CLEAN_ZONE_SCHEMA = {
    # one rectangle, in map coordinates (the camera's calibration_points)
    vol.Required("zone"): vol.All(cv.ensure_list, [_MAP_COORD], vol.Length(min=4, max=4)),
    vol.Optional("passes", default=1): vol.All(vol.Coerce(int), vol.Range(1, MAX_PASSES)),
}
SERVICE_GO_TO = "go_to"
GO_TO_SCHEMA = {vol.Required("x"): _MAP_COORD, vol.Required("y"): _MAP_COORD}
SERVICE_SET_SCHEDULE = "set_schedule"
SERVICE_DELETE_SCHEDULE = "delete_schedule"
_SLOT = vol.All(vol.Coerce(int), vol.Range(1, len(SCHEDULE_CODES)))
SET_SCHEDULE_SCHEMA = {
    # No slot: a new schedule in the first free one.
    vol.Optional("slot"): _SLOT,
    vol.Optional("time"): cv.string,
    vol.Optional("days"): vol.All(cv.ensure_list, [vol.All(vol.Coerce(int), vol.Range(0, 6))]),
    vol.Optional("enabled"): cv.boolean,
    # [] = whole home; names as in the app, or room numbers.
    vol.Optional("rooms"): vol.All(cv.ensure_list, [vol.Any(vol.Coerce(int), cv.string)]),
    vol.Optional("cycles"): vol.All(vol.Coerce(int), vol.Range(1, MAX_CYCLES)),
}
DELETE_SCHEDULE_SCHEMA = {vol.Required("slot"): _SLOT}


async def async_setup_entry(hass, entry, async_add_entities):
    data = hass.data[DOMAIN][entry.entry_id]
    if data.get("backend") == BACKEND_ILIFE_CLEAN:
        async_add_entities(TuyaVacuum(c) for c in data["coordinators"].values())
    else:
        async_add_entities(ILifeVacuum(c) for c in data["coordinators"].values())
    platform = entity_platform.async_get_current_platform()
    platform.async_register_entity_service(
        SERVICE_CLEAN_ROOMS, CLEAN_ROOMS_SCHEMA, "async_clean_rooms")
    platform.async_register_entity_service(
        SERVICE_CLEAN_ZONE, CLEAN_ZONE_SCHEMA, "async_clean_zone")
    platform.async_register_entity_service(
        SERVICE_GO_TO, GO_TO_SCHEMA, "async_go_to")
    platform.async_register_entity_service(
        SERVICE_SET_SCHEDULE, SET_SCHEDULE_SCHEMA, "async_set_schedule")
    platform.async_register_entity_service(
        SERVICE_DELETE_SCHEDULE, DELETE_SCHEDULE_SCHEMA, "async_delete_schedule")


def _protocol(coordinator) -> MapProtocol | type[MapProtocol]:
    """The coordinator's map protocol, or the one its productKey implies (no poll yet)."""
    return coordinator.protocol or detect(coordinator.api.device, None)


class ILifeVacuum(ILifeEntity, StateVacuumEntity):
    _attr_name = None  # main entity: uses the device name
    _base_features = (
        VacuumEntityFeature.START
        | VacuumEntityFeature.PAUSE
        | VacuumEntityFeature.STOP
        | VacuumEntityFeature.RETURN_HOME
        | VacuumEntityFeature.FAN_SPEED
        | VacuumEntityFeature.STATE
        | VacuumEntityFeature.LOCATE
    )

    def __init__(self, coordinator):
        super().__init__(coordinator)
        self._attr_unique_id = f"{self.api.iot_id}_vacuum"

    def _suction_mode(self) -> str:
        """How this model controls suction: VacWateState (default), else FanPower or
        MaxMode on models whose Thing Model has no VacWateState (e.g. V80 Pro, #45)."""
        data = self.coordinator.data or {}
        if "VacWateState" in data or not data:
            return "vws"
        if "FanPower" in data:
            return "fan_power"
        if "MaxMode" in data:
            return "max_mode"
        return "vws"

    @property
    def fan_speed_list(self):
        mode = self._suction_mode()
        if mode == "fan_power":
            return list(FAN_POWER_LEVELS)
        if mode == "max_mode":
            return list(MAX_MODE_LEVELS)
        return list(SUCTION_LEVELS)

    @property
    def supported_features(self):
        # send_command only carries the map commands (room / zone / go-to)
        proto = _protocol(self.coordinator)
        features = self._base_features
        if proto.commands:
            features |= VacuumEntityFeature.SEND_COMMAND
        if proto.rooms and CLEAN_AREA is not None and Segment is not None:
            features |= CLEAN_AREA
        return features

    @property
    def activity(self):
        wm = (self.coordinator.data or {}).get("WorkMode")
        if wm in CLEANING_MODES:
            return VacuumActivity.CLEANING
        if wm in RETURNING_MODES:
            return VacuumActivity.RETURNING
        if wm in DOCKED_MODES:
            return VacuumActivity.DOCKED
        if wm in PAUSED_MODES:
            return VacuumActivity.PAUSED
        return VacuumActivity.IDLE

    @property
    def fan_speed(self):
        data = self.coordinator.data or {}
        mode = self._suction_mode()
        if mode == "fan_power":
            return fan_power_label(data.get("FanPower"))
        if mode == "max_mode":
            return max_mode_label(data.get("MaxMode"))
        return suction_label(data.get("VacWateState"))

    async def _call(self, fn, *args):
        try:
            await self.hass.async_add_executor_job(fn, *args)
        except ILifeOfflineError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="device_offline"
            ) from err
        except ILifeError as err:
            raise HomeAssistantError(str(err)) from err

    async def _cmd(self, fn, *args, **optimistic):
        await self._call(fn, *args)
        self.coordinator.async_after_command(**optimistic)

    async def async_start(self):
        mode = self.coordinator.clean_mode
        await self._cmd(self.api.work_mode, mode, WorkMode=mode)

    async def async_pause(self):
        await self._cmd(self.api.work_mode, 12, WorkMode=12)

    async def async_stop(self, **kwargs):
        await self._cmd(self.api.work_mode, 2, WorkMode=2)

    async def async_return_to_base(self, **kwargs):
        await self._cmd(self.api.work_mode, 8, WorkMode=8)

    async def async_locate(self, **kwargs):
        await self._cmd(self.api.set_prop, "FindRobot", 1, 1)

    async def async_set_fan_speed(self, fan_speed, **kwargs):
        mode = self._suction_mode()
        if mode == "fan_power":
            if fan_speed not in FAN_POWER_LEVELS:
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="fan_speed_unsupported",
                    translation_placeholders={
                        "fan_speed": str(fan_speed),
                        "options": ", ".join(FAN_POWER_LEVELS),
                    },
                )
            val = FAN_POWER_LEVELS[fan_speed]
            await self._cmd(self.api.set_prop, "FanPower", val, None, False, FanPower=val)
            return
        if mode == "max_mode":
            if fan_speed not in MAX_MODE_LEVELS:
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="fan_speed_unsupported",
                    translation_placeholders={
                        "fan_speed": str(fan_speed),
                        "options": ", ".join(MAX_MODE_LEVELS),
                    },
                )
            val = MAX_MODE_LEVELS[fan_speed]
            await self._cmd(self.api.set_prop, "MaxMode", val, None, False, MaxMode=val)
            return
        if fan_speed not in SUCTION_LEVELS:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="fan_speed_unsupported",
                translation_placeholders={
                    "fan_speed": str(fan_speed),
                    "options": ", ".join(SUCTION_LEVELS),
                },
            )
        cur = (self.coordinator.data or {}).get("VacWateState")
        val = pack_vws(cur, suction=fan_speed)
        await self._cmd(self.api.set_prop, "VacWateState", val, None, False, VacWateState=val)

    def _unsupported(self, action):
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="ilife_clean_only",
            translation_placeholders={"action": action},
        )

    # --- map commands: available when the model's map protocol supports them ---
    @property
    def extra_state_attributes(self):
        proto = self.coordinator.protocol
        return proto.vacuum_attributes() if proto else None

    def _map_protocol(self, capability, action):
        proto = self.coordinator.protocol
        if proto is None or not getattr(proto, capability):
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="map_command_unsupported",
                translation_placeholders={"action": action},
            )
        proto.require_map(capability)
        return proto

    async def _prepare(self):
        """Like the app: leave the current job (standby) before a room / zone / go-to."""
        if (self.coordinator.data or {}).get("WorkMode") in BUSY_MODES:
            await self._call(self.api.work_mode, 2)
            await asyncio.sleep(1)

    async def async_clean_rooms(self, rooms, passes=1):
        """Clean the given rooms (ids or names as in the app), `passes` times."""
        mask = self._map_protocol("rooms", "clean rooms").room_mask(rooms)
        await self._prepare()
        await self._cmd(self.api.clean_rooms, mask, passes, WorkMode=20)

    # Home Assistant areas (vacuum.clean_area): one segment per room of the selected
    # saved map, id "<map id>_<room bit>" so a room of another map is never mixed up.
    def _segment_ids(self):
        proto = self.coordinator.protocol
        if proto is None or not proto.rooms or not proto.room_list:
            return None
        return {f"{proto.map_id}_{r['id']}" for r in proto.room_list}

    async def async_get_segments(self):
        proto = self.coordinator.protocol
        if proto is None or not proto.rooms:
            return []
        segs = []
        for r in proto.room_list:
            seg_id = f"{proto.map_id}_{r['id']}"
            try:
                segs.append(Segment(id=seg_id, name=r["name"], group=proto.map_name))
            except TypeError:  # Segment without `group` (first releases with CLEAN_AREA)
                segs.append(Segment(id=seg_id, name=r["name"]))
        return segs

    async def async_clean_segments(self, segment_ids, **kwargs):
        proto = self._map_protocol("rooms", "clean rooms")
        rooms = []
        for seg in segment_ids:
            map_id, _, bit = str(seg).partition("_")
            # segments of another saved map are ignored, as the robot cleans this one
            if map_id == str(proto.map_id) and bit.isdigit():
                rooms.append(int(bit))
        if not rooms:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="no_saved_map")
        await self.async_clean_rooms(rooms)

    @callback
    def _handle_coordinator_update(self) -> None:
        """Flag (repair issue) rooms that changed since they were mapped to HA areas."""
        super()._handle_coordinator_update()
        if CLEAN_AREA is None or CLEAN_AREA not in self.supported_features:
            return
        current = self._segment_ids()
        if current is None or self.registry_entry is None:
            return  # no rooms decoded yet: no false alarm
        last_seen = self.last_seen_segments
        if last_seen is not None and current != {seg.id for seg in last_seen}:
            self.async_create_segments_issue()

    @staticmethod
    def _check_coords(command, *values):
        # vacuum.send_command reaches here without the services' schema
        if not all(MAP_COORD_MIN <= v <= MAP_COORD_MAX for v in values):
            raise HomeAssistantError(
                f"{command}: map coordinates must be between {MAP_COORD_MIN} and "
                f"{MAP_COORD_MAX}")

    async def async_clean_zone(self, zone, passes=1):
        self._map_protocol("zones", "clean zone")
        self._check_coords("clean zone", *zone)
        await self._prepare()
        await self._cmd(self.api.clean_zone, *zone, passes, WorkMode=19)

    async def async_go_to(self, x, y):
        self._map_protocol("goto", "go to")
        self._check_coords("go to", x, y)
        await self._prepare()
        await self._cmd(self.api.go_to, x, y)

    async def async_send_command(self, command, params=None, **kwargs):
        """The map commands under the names map cards send: clean_rooms /
        app_segment_clean ({rooms|segments: [...]} or a list), clean_zone /
        app_zoned_clean ({zone: [x1, y1, x2, y2]} or [[x1, y1, x2, y2, passes]]),
        go_to / app_goto_target ({x, y} or [x, y])."""
        p = params if params is not None else {}

        def bad(expected):
            return HomeAssistantError(f"{command}: params must be {expected}")

        if command in ("clean_rooms", "app_segment_clean", "segment_clean"):
            rooms = p.get("rooms", p.get("segments")) if isinstance(p, dict) else p
            if not rooms:
                raise bad("a list of rooms")
            await self.async_clean_rooms(cv.ensure_list(rooms),
                                         int(p.get("passes", 1)) if isinstance(p, dict) else 1)
        elif command in ("clean_zone", "app_zoned_clean", "zoned_clean"):
            if isinstance(p, dict):
                zone, passes = p.get("zone"), p.get("passes", 1)
            else:
                zones = p if p and isinstance(p[0], (list, tuple)) else [p]
                if len(zones) != 1:
                    raise HomeAssistantError("This vacuum cleans one zone per command")
                zone, passes = list(zones[0][:4]), (zones[0][4] if len(zones[0]) > 4 else 1)
            if not isinstance(zone, (list, tuple)) or len(zone) != 4:
                raise bad("[x1, y1, x2, y2]")
            try:
                zone, passes = [float(v) for v in zone], int(passes)
            except (TypeError, ValueError) as err:
                raise bad("[x1, y1, x2, y2]") from err
            await self.async_clean_zone(zone, max(1, min(MAX_PASSES, passes)))
        elif command in ("go_to", "app_goto_target", "goto"):
            xy = (p.get("x"), p.get("y")) if isinstance(p, dict) else tuple(p)[:2]
            try:
                x, y = (float(v) for v in xy)
            except (TypeError, ValueError) as err:
                raise bad("{x, y} or [x, y]") from err
            await self.async_go_to(x, y)
        else:
            raise HomeAssistantError(f"Unsupported command: {command}")

    async def async_set_schedule(self, **kwargs):
        self._unsupported("set schedule")

    async def async_delete_schedule(self, slot):
        self._unsupported("delete schedule")


class TuyaVacuum(TuyaEntity, StateVacuumEntity):
    """ILIFE Clean (Tuya) vacuum. Features/commands are derived from the device's own
    live /specifications response — nothing here assumes a DP the device didn't advertise."""

    _attr_name = None

    def __init__(self, coordinator):
        super().__init__(coordinator)
        self._attr_unique_id = f"{self.api.device_id}_vacuum"
        functions = coordinator.spec_functions

        # Each action is resolved once, against this device's own spec, into the list of
        # data points to write for it. A feature is advertised only when there is a
        # command to back it.
        #
        # The run flag and the pause flag are written **together**, in one Tuya command.
        # That is not belt and braces: ILIFE firmware ignores `power_go` on its own
        # (v0.6.0 sent exactly that, Tuya accepted it, and three vacuums did nothing —
        # #3, #23, #24), while tuya-local drives the same robots locally by always
        # writing both flags in the same frame, and works. Home Assistant's own Tuya
        # integration sends `power_go` alone, so it has the same blind spot.
        run = run_flag(functions)
        halt = command_for(functions, TUYA_DP_POWER_GO, "stop", "standby", "idle",
                           boolean=False) \
            or command_for(functions, TUYA_DP_SWITCH, "stop", "standby", "idle",
                           boolean=False)
        # Never derive pause from a Boolean power_go: false there means stop, not pause.
        hold = command_for(functions, TUYA_DP_PAUSE, "pause", boolean=True) \
            or enum_command(functions, TUYA_DP_POWER_GO, "pause")
        unhold = unpause_flag(functions)
        full_clean = enum_command(functions, TUYA_DP_MODE, *TUYA_MODE_FULL_CLEAN)

        # Each list is mode first, then the run flag, then the pause flag.
        #
        # START means "clean the place", so it asks for the full-clean mode as well:
        # writing `mode` is what demonstrably starts these robots (#24), and a device
        # left in `part`/`zone` would otherwise answer Start with a spot clean. The
        # Cleaning mode select remains the way to ask for those.
        #
        # Each action only exists if something can really perform it. In particular
        # PAUSE requires a genuine pause data point: a Boolean `power_go` set to false
        # means stop, and offering that as pause would quietly lose the user's place.
        self._cmd_start = (merge_commands(full_clean, run, unhold)
                           if (full_clean or run) else [])
        self._cmd_resume = merge_commands(unhold, run) if (run or unhold) else []
        self._cmd_pause = merge_commands(hold, halt) if hold else []
        self._cmd_stop = merge_commands(halt, unhold) if halt else []
        self._cmd_return = return_commands(functions)
        self._cmd_locate = merge_commands(
            command_for(functions, TUYA_DP_LOCATE, "seek", boolean=True))
        # Suction is the fan speed every ILIFE Clean model advertises; exposing it as
        # the vacuum's own fan_speed is what the Lovelace card (and HA's stock vacuum
        # card) drive, instead of a nameless generic select nothing knows about.
        # The thing model may accept more than the spec (A30 Pro: "closed", for
        # mopping only); coordinator.async_write routes those values accordingly.
        self._suction_range = [str(v) for v in coordinator.enum_range(TUYA_DP_SUCTION)]

        features = VacuumEntityFeature.STATE
        if self._cmd_start:
            features |= VacuumEntityFeature.START
        if self._cmd_stop:
            features |= VacuumEntityFeature.STOP
        if self._cmd_pause:
            features |= VacuumEntityFeature.PAUSE
        if self._cmd_return:
            features |= VacuumEntityFeature.RETURN_HOME
        if self._cmd_locate:
            features |= VacuumEntityFeature.LOCATE
        if self._suction_range:
            features |= VacuumEntityFeature.FAN_SPEED
            self._attr_fan_speed_list = self._suction_range
        self._attr_supported_features = features

    @property
    def activity(self):
        data = self.coordinator.data or {}
        status = data.get(TUYA_DP_STATUS)
        if isinstance(status, str):
            s = status.lower()
            if s in TUYA_STATUS_DOCKED:
                return VacuumActivity.DOCKED
            if s in TUYA_STATUS_RETURNING:
                return VacuumActivity.RETURNING
            if s in TUYA_STATUS_PAUSED:
                return VacuumActivity.PAUSED
            if s in TUYA_STATUS_IDLE:
                return VacuumActivity.IDLE
            if s in TUYA_STATUS_CLEANING:
                return VacuumActivity.CLEANING
            # An unrecognised status used to mean "cleaning", which reported a docked
            # vacuum as cleaning for good. Charging is the value models rename most, so
            # try that, then believe the run flags over a guess.
            if "charg" in s or "dock" in s:
                return VacuumActivity.DOCKED
        if data.get(TUYA_DP_PAUSE) is True:
            return VacuumActivity.PAUSED
        if data.get(TUYA_DP_POWER_GO) is True or data.get(TUYA_DP_SWITCH) is True:
            return VacuumActivity.CLEANING
        return VacuumActivity.IDLE

    @property
    def fan_speed(self):
        v = (self.coordinator.data or {}).get(TUYA_DP_SUCTION)
        return None if v is None else str(v)

    def _tuya_attributes(self):
        data = self.coordinator.data or {}
        attrs = {}
        fault = data.get(TUYA_DP_FAULT)
        if fault:
            attrs["fault"] = fault
        for key, code in (
            ("total_clean_count", TUYA_DP_TOTAL_CLEAN_COUNT),
            ("total_clean_area", TUYA_DP_TOTAL_CLEAN_AREA),
            ("total_clean_time", TUYA_DP_TOTAL_CLEAN_TIME),
        ):
            value = data.get(code)
            if value is not None:
                attrs[key] = value
        return attrs

    async def _send_many(self, commands):
        try:
            await self.hass.async_add_executor_job(self.api.send_many, commands)
        except TuyaOfflineError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="device_offline"
            ) from err
        except TuyaError as err:
            raise HomeAssistantError(str(err)) from err
        await self.coordinator.async_request_refresh()

    async def _run(self, commands, action):
        if not commands:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="command_unsupported",
                translation_placeholders={
                    "action": action,
                    "device": self.api.device.get("product_name") or "this vacuum",
                },
            )
        await self._send_many(commands)

    @property
    def _is_paused(self):
        data = self.coordinator.data or {}
        if data.get(TUYA_DP_PAUSE) is True:
            return True
        return str(data.get(TUYA_DP_STATUS) or "").lower() in TUYA_STATUS_PAUSED

    async def async_start(self):
        # Resuming a paused clean must not restart it from scratch, which asking for
        # the full-clean mode again would do.
        if self._is_paused and self._cmd_resume:
            await self._send_many(self._cmd_resume)
            return
        await self._run(self._cmd_start, "start")

    async def async_pause(self):
        await self._run(self._cmd_pause, "pause")

    async def async_stop(self, **kwargs):
        await self._run(self._cmd_stop, "stop")

    async def async_return_to_base(self, **kwargs):
        await self._run(self._cmd_return, "return to base")

    async def async_locate(self, **kwargs):
        await self._run(self._cmd_locate, "locate")

    async def async_set_fan_speed(self, fan_speed, **kwargs):
        if fan_speed not in self._suction_range:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="fan_speed_unsupported",
                translation_placeholders={
                    "fan_speed": str(fan_speed),
                    "options": ", ".join(self._suction_range) or "none",
                },
            )
        try:
            await self.coordinator.async_write(TUYA_DP_SUCTION, fan_speed)
        except TuyaOfflineError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="device_offline"
            ) from err
        except TuyaError as err:
            raise HomeAssistantError(str(err)) from err

    @property
    def extra_state_attributes(self):
        attrs = self._tuya_attributes()
        rooms = self.coordinator.rooms
        if rooms:
            attrs["rooms"] = rooms
        return attrs

    def _room_id(self, room) -> int:
        """A room given by id or by its name in the app: case-insensitive, and spaces
        aside when that is unambiguous (the app writes "Room1" where the map, and
        this integration, say "Room 1")."""
        names = self.coordinator.rooms
        if isinstance(room, int) or str(room).strip().isdigit():
            return int(room)
        wanted = str(room).strip().casefold()
        hits = [room_id for room_id, name in names.items() if name.casefold() == wanted]
        if not hits:
            squeezed = "".join(wanted.split())
            hits = [room_id for room_id, name in names.items()
                    if "".join(name.casefold().split()) == squeezed]
        if len(hits) == 1:
            return hits[0]
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="room_ambiguous" if hits else "room_unknown",
            translation_placeholders={
                "room": str(room),
                "rooms": ", ".join(f"{name} ({room_id})" for room_id, name in
                                   sorted(names.items())) or "none",
            },
        )

    async def async_clean_rooms(self, rooms, passes=1):
        """Clean the given rooms, each `passes` times (2 adds a crosswise pass)."""
        if not self.coordinator.supports_room_clean:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="command_unsupported",
                translation_placeholders={
                    "action": "clean rooms",
                    "device": self.api.device.get("product_name") or "this vacuum",
                },
            )
        try:
            value = clean_rooms_value([self._room_id(room) for room in rooms], passes)
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err
        await self._write(CLEAN_ROOMS_CODE, value)

    async def _write(self, code, value):
        try:
            await self.coordinator.async_write(code, value)
        except TuyaOfflineError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="device_offline"
            ) from err
        except TuyaError as err:
            raise HomeAssistantError(str(err)) from err

    async def async_clean_zone(self, zone, passes=1):
        self._unsupported_map("clean zone")

    async def async_go_to(self, x, y):
        self._unsupported_map("go to")

    def _unsupported_map(self, action):
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="command_unsupported",
            translation_placeholders={
                "action": action,
                "device": self.api.device.get("product_name") or "this vacuum",
            },
        )

    async def async_set_schedule(self, slot=None, time=None, days=None, enabled=None,
                                 rooms=None, cycles=None):
        """Create a schedule (no slot) or change the given fields of one."""
        properties = self.coordinator.properties
        if slot is None:
            slot = next((n for n, code in enumerate(SCHEDULE_CODES, start=1)
                         if code in properties
                         and parse_schedule(properties.get(code)) is None), None)
            if slot is None and any(code in properties for code in SCHEDULE_CODES):
                raise HomeAssistantError("all schedule slots are in use")
        self._check_schedule_slot(slot, "set schedule")
        code = SCHEDULE_CODES[slot - 1]
        existing = properties.get(code)
        if parse_schedule(existing) is None and (time is None or not days):
            raise HomeAssistantError("a new schedule needs a time and at least one day")
        try:
            value = build_schedule(
                existing, time=time, days=days, enabled=enabled, cycles=cycles,
                rooms=None if rooms is None else [self._room_id(room) for room in rooms],
            )
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err
        await self._write(code, value)

    async def async_delete_schedule(self, slot):
        self._check_schedule_slot(slot, "delete schedule")
        await self._write(SCHEDULE_CODES[slot - 1], EMPTY_SLOT)

    def _check_schedule_slot(self, slot, action):
        """Only write a schedule slot this vacuum actually reports."""
        if slot is None or SCHEDULE_CODES[slot - 1] not in self.coordinator.properties:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="command_unsupported",
                translation_placeholders={
                    "action": action,
                    "device": self.api.device.get("product_name") or "this vacuum",
                },
            )
