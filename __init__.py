"""HA DPL —— 让小度有屏技能显示 Home Assistant 面板。

对外暴露一个 HTTP 端点（无需 HA 鉴权，靠 URL 里的 secret 保护）：

    POST /api/ha_dpl/<secret>   ← DuerOS 技能的 WebService 地址
    GET  /api/ha_dpl/<secret>   ← 调试用，直接返回 DPL document JSON

configuration.yaml:

    ha_dpl:
      secret: "your-random-secret"
      rooms:
        - 客厅
        - 卧室
"""
from __future__ import annotations

import json
import logging
import time
from datetime import datetime
from typing import Any

import voluptuous as vol
from aiohttp import web

from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import CLIMATE_STATE, DOMAIN, REFRESH_TIMER_ID
from .dpl import build_document, build_minimal_document, build_response

_LOGGER = logging.getLogger(__name__)

__all__ = ["async_setup", "CONFIG_SCHEMA"]

CONFIG_SCHEMA = vol.Schema(
    {
        vol.Optional(DOMAIN): vol.Schema(
            {
                vol.Required("secret"): cv.string,
                vol.Optional("rooms", default=[]): cv.ensure_list,
                vol.Optional("minimal", default=False): cv.boolean,
                vol.Optional("refresh_minutes", default=5): cv.positive_int,
            }
        )
    },
    extra=vol.ALLOW_EXTRA,
)


# ══════════════════════════ 状态读取 ══════════════════════════

def _fmt_num(value: Any) -> str:
    try:
        return f"{float(value):g}"
    except (TypeError, ValueError):
        return str(value)


def _clean_name(name: Any) -> str:
    """Xiaomi Miot 常把名字拼成「客厅新风机 新风机」，去掉重复后缀。"""
    text = str(name or "").strip()
    parts = text.split()
    if len(parts) >= 2:
        head = parts[0]
        tail = " ".join(parts[1:])
        # 「客厅新风机 / 新风机」→ tail 全在 head 里
        # 「主卧新风 / 新风机」→ tail 前两字「新风」在 head 里
        if tail and (tail in head or (len(tail) >= 2 and tail[:2] in head)):
            return head
    return text


def _format_reading(raw: str, unit: str) -> str:
    """数值统一保留 1 位小数；华氏度转摄氏度。"""
    try:
        num = float(raw)
    except (TypeError, ValueError):
        return f"{raw}{unit}"

    if unit in ("°F", "℉", "F"):
        num = (num - 32) * 5 / 9
        unit = "°C"

    return f"{num:.1f}{unit}"


def _sensor_tile_data(hass: HomeAssistant, entity_id: str, label: str | None) -> dict | None:
    state = hass.states.get(entity_id)
    if state is None:
        return None
    if state.state in ("unknown", "unavailable"):
        return {"label": label or entity_id, "value": "--"}

    attr = state.attributes
    unit = attr.get("unit_of_measurement") or ""
    dc = attr.get("device_class")

    if label is None:
        if dc == "temperature":
            label = "温度"
        elif dc == "humidity":
            label = "湿度"
        else:
            label = attr.get("friendly_name") or entity_id

    return {"label": label, "value": _format_reading(state.state, unit)}


def _device_data(hass: HomeAssistant, entity_id: str, label: str | None) -> dict | None:
    state = hass.states.get(entity_id)
    if state is None:
        return None

    domain = entity_id.split(".")[0]
    attr = state.attributes
    st = state.state

    if label is None:
        label = _clean_name(attr.get("friendly_name") or entity_id)

    if domain == "climate":
        hvac = CLIMATE_STATE.get(st, st)
        if st in ("off", "unavailable", "unknown"):
            status = "已关闭"
        else:
            parts = [hvac]
            tgt = attr.get("temperature")
            cur = attr.get("current_temperature")
            if tgt is not None:
                parts.append(f"设定 {_fmt_num(tgt)}°C")
            if cur is not None:
                parts.append(f"室温 {_fmt_num(cur)}°C")
            status = " · ".join(parts)
    elif domain == "fan":
        status = "运行中" if st == "on" else "已关闭"
    elif domain in ("switch", "light"):
        status = "已开启" if st == "on" else "已关闭"
    else:
        status = st

    if domain == "climate":
        active = st not in ("off", "unavailable", "unknown")
    elif domain in ("fan", "switch", "light"):
        active = st == "on"
    else:
        active = st not in ("off", "unavailable", "unknown", "")

    return {
        "entity_id": entity_id,
        "kind": domain,
        "label": label,
        "state": st,
        "status": status,
        "active": active,
    }


# ══════════════════════════ 区域解析 ══════════════════════════

def _entities_in_area(hass: HomeAssistant, area_name: str) -> list[str]:
    """按区域名找到该区域下所有实体（含通过设备继承区域的）。"""
    area_reg = ar.async_get(hass)
    target_id = None
    for area in area_reg.async_list_areas():
        if area.name == area_name:
            target_id = area.id
            break
    if not target_id:
        return []

    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)

    out: list[str] = []
    for entry in ent_reg.entities.values():
        if getattr(entry, "disabled_by", None):
            continue
        area_id = entry.area_id
        if not area_id and entry.device_id:
            dev = dev_reg.async_get(entry.device_id)
            if dev is not None:
                area_id = dev.area_id
        if area_id == target_id:
            out.append(entry.entity_id)
    return out


def _room_config(raw: Any) -> dict:
    """rooms 项可以是字符串（区域名）或字典。"""
    if isinstance(raw, str):
        return {"name": raw}
    if isinstance(raw, dict):
        return dict(raw)
    return {}


def _room_data(hass: HomeAssistant, raw: Any) -> dict | None:
    cfg = _room_config(raw)
    name = cfg.get("name") or cfg.get("area") or "房间"
    area_name = cfg.get("area") or name

    area_entities = _entities_in_area(hass, area_name)
    # None = 没写该字段 → 自动发现；[] = 显式写空 → 不显示也不自动发现
    sensors_cfg = cfg.get("sensors")
    devices_cfg = cfg.get("devices")
    explicit_sensors = sensors_cfg or []
    explicit_devices = devices_cfg or []

    sensors: list[dict] = []
    devices: list[dict] = []
    seen: set[str] = set()

    # —— 传感器 ——
    if sensors_cfg is not None:
        for item in explicit_sensors:
            if isinstance(item, dict):
                eid = item.get("entity_id", "")
                label = item.get("label")
            else:
                eid, label = str(item), None
            tile = _sensor_tile_data(hass, eid, label)
            if tile:
                sensors.append(tile)
                seen.add(eid)
    else:
        # 自动发现：每个 device_class 只取一个（客厅常有空调回传+温湿度计多个温度）
        seen_dc: set[str] = set()
        for eid in sorted(area_entities):
            if not eid.startswith("sensor."):
                continue
            state = hass.states.get(eid)
            if state is None:
                continue
            dc = state.attributes.get("device_class")
            if dc not in ("temperature", "humidity"):
                continue
            if dc in seen_dc:
                continue
            seen_dc.add(dc)
            tile = _sensor_tile_data(hass, eid, None)
            if tile:
                sensors.append(tile)
                seen.add(eid)

    # —— 设备 ——
    def _add_device(eid: str, label: str | None) -> None:
        if eid in seen:
            return
        dev = _device_data(hass, eid, label)
        if dev:
            devices.append(dev)
            seen.add(eid)

    if devices_cfg is not None:
        for item in explicit_devices:
            if isinstance(item, dict):
                _add_device(item.get("entity_id", ""), item.get("label"))
            else:
                _add_device(str(item), None)
    else:
        for eid in area_entities:
            if eid.startswith("climate.") or eid.startswith("fan."):
                _add_device(eid, None)

    # 统一顺序：温度在前、湿度在后（否则按 entity_id 排序，两个房间可能一正一反）
    _order = {"温度": 0, "湿度": 1}
    sensors.sort(key=lambda s: _order.get(s["label"], 9))

    if not sensors and not devices and sensors_cfg is None and devices_cfg is None:
        _LOGGER.warning(
            "ha_dpl: 区域「%s」没找到可用实体（检查 HA 里是否给实体分配了该区域）",
            area_name,
        )

    return {"name": name, "sensors": sensors, "devices": devices}


async def _build_doc(hass: HomeAssistant, clock: str = "") -> dict:
    conf = hass.data.get(DOMAIN) or {}
    if conf.get("minimal"):
        return build_minimal_document(clock=clock)
    rooms_cfg = conf.get("rooms") or []
    rooms: list[dict] = []
    for raw in rooms_cfg:
        room = _room_data(hass, raw)
        # 跳过没抓到实体的空区域（比如配了但 HA 里没分区的门厅），省文档体积
        if room and (room.get("sensors") or room.get("devices")):
            rooms.append(room)
    if not rooms:
        rooms = [{"name": "未配置房间", "sensors": [], "devices": []}]
    minutes = int(conf.get("refresh_minutes", 5) or 0)
    return build_document(rooms, clock=clock, refresh_ms=minutes * 60000)


# ══════════════════════════ 动作执行 ══════════════════════════

async def _apply_action(hass: HomeAssistant, args: list[Any]) -> str:
    if not args:
        return "已刷新"

    action = str(args[0] or "")
    entity_id = str(args[1]) if len(args) > 1 else ""

    if action == "refresh" or not entity_id:
        return "已刷新"

    domain = entity_id.split(".")[0] if "." in entity_id else ""
    state = hass.states.get(entity_id)

    try:
        if action == "on":
            if domain == "climate":
                if hass.services.has_service("climate", "turn_on"):
                    await hass.services.async_call(
                        "climate", "turn_on", {"entity_id": entity_id}, blocking=True
                    )
                else:
                    mode = "cool"
                    await hass.services.async_call(
                        "climate",
                        "set_hvac_mode",
                        {"entity_id": entity_id, "hvac_mode": mode},
                        blocking=True,
                    )
                return "已打开"
            svc = {"fan": "turn_on", "switch": "turn_on", "light": "turn_on"}.get(domain)
            if svc:
                await hass.services.async_call(
                    domain, svc, {"entity_id": entity_id}, blocking=True
                )
                return "已打开"
            return "这个设备不支持开关"

        if action == "off":
            if domain == "climate":
                if hass.services.has_service("climate", "turn_off"):
                    await hass.services.async_call(
                        "climate", "turn_off", {"entity_id": entity_id}, blocking=True
                    )
                else:
                    await hass.services.async_call(
                        "climate",
                        "set_hvac_mode",
                        {"entity_id": entity_id, "hvac_mode": "off"},
                        blocking=True,
                    )
                return "已关闭"
            svc = {"fan": "turn_off", "switch": "turn_off", "light": "turn_off"}.get(domain)
            if svc:
                await hass.services.async_call(
                    domain, svc, {"entity_id": entity_id}, blocking=True
                )
                return "已关闭"
            return "这个设备不支持开关"

        if action in ("temp_up", "temp_down"):
            delta = 1 if action == "temp_up" else -1
            current = None
            if state is not None:
                current = state.attributes.get("temperature")
                if current is None:
                    current = state.attributes.get("current_temperature")
            if current is None:
                current = 26
            new_temp = round(float(current) + delta, 1)
            await hass.services.async_call(
                "climate",
                "set_temperature",
                {"entity_id": entity_id, "temperature": new_temp},
                blocking=True,
            )
            return f"已设为 {new_temp:g} 度"

    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("ha_dpl: 执行 %s %s 失败: %s", action, entity_id, err)
        return "操作失败"

    return "未知操作"


def _extract_args(req: dict) -> list[Any]:
    """从 UserEvent 请求里取 SendEvent 的 arguments。"""
    payload = req.get("payload") or {}
    source = payload.get("source") or {}

    args = source.get("selfArguments")
    if args:
        return list(args)

    # 某些版本会直接把 arguments 放在 payload 里
    args = payload.get("arguments")
    if args:
        return list(args)

    return []


# ══════════════════════════ HTTP 端点 ══════════════════════════

def _dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False)


class HaDplView(HomeAssistantView):
    """小度有屏技能对应的 WebService 端点。"""

    url = "/api/ha_dpl/{secret}"
    name = "api:ha_dpl"
    requires_auth = False

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    def _check(self, secret: str) -> bool:
        conf = self.hass.data.get(DOMAIN) or {}
        expected = conf.get("secret") or ""
        return bool(expected) and secret == expected

    async def post(self, request: web.Request, secret: str) -> web.Response:
        if not self._check(secret):
            return web.Response(status=403, text="forbidden")

        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            return web.json_response({"error": "invalid json"}, status=400, dumps=_dumps)

        try:
            resp = await _handle_request(self.hass, body)
        except Exception as err:  # noqa: BLE001
            _LOGGER.exception("ha_dpl: 处理请求失败: %s", err)
            resp = {
                "version": "2.0",
                "response": {
                    "outputSpeech": {"type": "PlainText", "text": "面板出了点问题"},
                    "shouldEndSession": True,
                },
            }

        _LOGGER.debug("ha_dpl: 响应 %s", _dumps(resp)[:800])
        return web.json_response(resp, dumps=_dumps)

    async def get(self, request: web.Request, secret: str) -> web.Response:
        """调试用：浏览器/curl 直接看当前会渲染成的 DPL 文档。"""
        if not self._check(secret):
            return web.Response(status=403, text="forbidden")
        doc = await _build_doc(self.hass)
        return web.json_response({"ok": True, "document": doc}, dumps=_dumps)


async def _handle_request(hass: HomeAssistant, body: dict) -> dict:
    req = body.get("request") or {}
    rtype = str(req.get("type") or "")
    token = f"ha-dpl-{int(time.time())}"
    clock = datetime.now().strftime("%H:%M")

    _LOGGER.warning("ha_dpl: 收到请求 type=%s", rtype or "unknown")

    # —— 点击 / 定时事件 ——
    payload = req.get("payload") or {}
    component_id = str(payload.get("componentId") or "")
    if "event" in rtype.lower() or component_id:
        args = _extract_args(req)
        # 定时器到点：只换数据，不出声、不执行动作
        if component_id == REFRESH_TIMER_ID or (args and str(args[0]) == "timer_refresh"):
            _LOGGER.warning("ha_dpl: 定时自动刷新")
            doc = await _build_doc(hass, clock=clock)
            return build_response(doc, speech="", token=token)

        speech = await _apply_action(hass, args)
        doc = await _build_doc(hass, clock=clock)
        return build_response(doc, speech=speech, token=token)

    # —— 会话结束 ——
    if rtype == "SessionEndedRequest":
        return {
            "version": "2.0",
            "response": {"directives": [], "shouldEndSession": True},
        }

    # —— LaunchRequest / IntentRequest ——
    intent_name = ""
    if rtype == "IntentRequest":
        intents = req.get("intents") or req.get("intent")
        if isinstance(intents, list) and intents:
            intent_name = str(intents[0].get("name") or "")
        elif isinstance(intents, dict):
            intent_name = str(intents.get("name") or "")
    speech = "面板已刷新" if "refresh" in intent_name.lower() else "好"

    doc = await _build_doc(hass, clock=clock)
    return build_response(doc, speech=speech, token=token)


# ══════════════════════════ 入口 ══════════════════════════

async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    conf = config.get(DOMAIN)
    if not conf:
        _LOGGER.warning("ha_dpl: configuration.yaml 里没有 ha_dpl: 段，跳过")
        return True

    secret = str(conf.get("secret") or "").strip()
    if len(secret) < 8:
        _LOGGER.error("ha_dpl: secret 至少 8 位字符")
        return False

    rooms = conf.get("rooms") or []
    hass.data[DOMAIN] = {
        "secret": secret,
        "rooms": rooms,
        "minimal": bool(conf.get("minimal", False)),
        "refresh_minutes": int(conf.get("refresh_minutes", 5) or 0),
    }

    if hass.http is None:
        _LOGGER.error("ha_dpl: http 组件未加载，无法注册端点")
        return False

    hass.http.register_view(HaDplView(hass))
    _LOGGER.warning(
        "ha_dpl: 已注册 /api/ha_dpl/<secret>，房间 %d 个", len(rooms)
    )
    return True
