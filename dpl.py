"""DPL 2.0 文档构建 —— 小度在家 7 寸屏面板。

结构（1024×600 横屏）：
┌─────────────────────────────────────────────┐
│ 家庭面板 · 12:34                    [刷新]  │
├──────────────────────┬──────────────────────┤
│ 客厅                 │ 卧室                 │
│ ┌────────┬────────┐  │ ┌────────┬────────┐  │
│ │ 温度   │ 湿度   │  │ │ 温度   │ 湿度   │  │
│ │ 23.5°C │ 55%    │  │ │ 24.1°C │ 52%    │  │
│ └────────┴────────┘  │ └────────┴────────┘  │
│ 空调  制冷 26°C [开][关][-][+]                │
│ 新风机  开            [开][关]               │
└──────────────────────┴──────────────────────┘
"""
from __future__ import annotations

from typing import Any

from .const import (
    C_BG,
    C_BLUE,
    C_CARD,
    C_GHOST,
    C_GREEN,
    C_INNER,
    C_ON,
    C_RED,
    C_SUB,
    C_TEXT,
    C_YELLOW,
    DEFAULT_REFRESH_MINUTES,
    PAGE_DURATION,
    REFRESH_TIMER_ID,
)


# ────────────────────────── 基础组件 ──────────────────────────

def _text(value: Any, size: str = "16dp", color: str = C_TEXT, **styles: Any) -> dict:
    st: dict[str, Any] = {"font-size": size, "color": color}
    st.update(styles)
    return {"type": "Text", "props": {"text": str(value)}, "styles": st}


def button(
    cid: str,
    label: str,
    args: list[str],
    *,
    bg: str = C_BLUE,
    fg: str = "#ffffff",
    width: str = "52dp",
    voice: str | None = None,
) -> dict:
    """可点击按钮。用 Container + Text 实现（Container 一定支持 onClick）。"""
    node: dict[str, Any] = {
        "type": "Container",
        "componentId": cid,
        "styles": {
            "width": width,
            "height": "36dp",
            "background-color": bg,
            "border-radius": "9dp",
            "justify-content": "center",
            "align-items": "center",
            "margin-left": "8dp",
        },
        "events": {
            "onClick": [
                {
                    "type": "SendEvent",
                    "componentId": cid,
                    "arguments": args,
                }
            ]
        },
        "items": [_text(label, "16dp", fg)],
    }
    if voice:
        node["props"] = {
            "enableVoice": True,
            "voiceAction": "click",
            "voiceConfig": f"click.name: {voice};",
        }
    return node


# ────────────────────────── 业务组件 ──────────────────────────

def _sensor_tile(label: str, value: str) -> dict:
    return {
        "type": "Container",
        "styles": {
            "flex": 1,
            "flex-direction": "column",
            "background-color": C_INNER,
            "border-radius": "12dp",
            "padding": "12dp",
            "margin-right": "8dp",
            "justify-content": "center",
        },
        "items": [
            _text(label, "15dp", C_YELLOW, **{"margin-bottom": "4dp"}),
            _text(value, "30dp", C_TEXT),
        ],
    }


def _refresh_timer(interval_ms: int) -> dict:
    """不可见的定时器：到点就向服务端发一次 UserEvent，用来拉新数据。

    delay 与 duration 都设成同一值 —— 否则首轮会在 0 秒立刻触发，
    导致「渲染 → 立刻触发 → 再渲染」的死循环。
    """
    return {
        "type": "Timer",
        "componentId": REFRESH_TIMER_ID,
        "props": {
            "duration": str(interval_ms),
            "delay": str(interval_ms),
            "repeatCount": "infinite",
            "autoplay": True,
            "tasks": [
                {
                    "type": "SendEvent",
                    "componentId": REFRESH_TIMER_ID,
                    "arguments": ["timer_refresh", "", ""],
                }
            ],
        },
    }


def _label_lines(label: str, kind: str) -> list[str]:
    """设备名分行的规则。

    - 显式写死：label 里带 \\n（配置里写 "客厅\\n空调"）
    - 自动拆：空调且正好 4 个字（客厅空调 → 客厅 / 空调）
    """
    text = str(label or "").strip()
    if "\n" in text:
        return [ln.strip() for ln in text.split("\n") if ln.strip()]
    if kind == "climate" and len(text) == 4:
        return [text[:2], text[2:]]
    return [text]


def _device_row(room_key: str, dev: dict) -> dict:
    """一行设备：左侧名称+状态，右侧按钮组。"""
    entity_id: str = dev["entity_id"]
    kind: str = dev["kind"]
    eid_key = entity_id.replace(".", "_")
    voice_name = str(dev["label"] or "").replace("\n", "").strip()

    name_items = [_text(ln, "17dp", C_TEXT) for ln in _label_lines(dev["label"], kind)]
    # 状态跟随设备开关状态改色：开着 → 红，关着 → 灰
    status_color = C_ON if dev.get("active") else C_SUB
    name_items.append(_text(dev["status"], "14dp", status_color))

    row_items: list[dict] = [
        {
            "type": "Container",
            "styles": {"flex": 1, "flex-direction": "column"},
            "items": name_items,
        }
    ]

    actions: list[dict] = row_items[0]["items"]
    btn_wrap = {
        "type": "Container",
        "styles": {"flex-direction": "row", "align-items": "center"},
        "items": [],
    }
    btns = btn_wrap["items"]

    if kind == "climate":
        is_on = dev["state"] not in ("off", "unavailable", "unknown")
        btns.append(
            button(
                f"btn_{eid_key}_on",
                "开",
                ["on", entity_id, ""],
                bg=C_GREEN if not is_on else C_GHOST,
                voice=f"{voice_name}开",
            )
        )
        btns.append(
            button(
                f"btn_{eid_key}_off",
                "关",
                ["off", entity_id, ""],
                bg=C_RED if is_on else C_GHOST,
                voice=f"{voice_name}关",
            )
        )
        btns.append(
            button(
                f"btn_{eid_key}_down",
                "−",
                ["temp_down", entity_id, ""],
                bg=C_GHOST,
                width="40dp",
                voice=f"{voice_name}降温",
            )
        )
        btns.append(
            button(
                f"btn_{eid_key}_up",
                "+",
                ["temp_up", entity_id, ""],
                bg=C_GHOST,
                width="40dp",
                voice=f"{voice_name}升温",
            )
        )
    else:
        is_on = dev["state"] == "on"
        btns.append(
            button(
                f"btn_{eid_key}_on",
                "开",
                ["on", entity_id, ""],
                bg=C_GREEN if not is_on else C_GHOST,
                voice=f"{voice_name}开",
            )
        )
        btns.append(
            button(
                f"btn_{eid_key}_off",
                "关",
                ["off", entity_id, ""],
                bg=C_RED if is_on else C_GHOST,
                voice=f"{voice_name}关",
            )
        )

    row_items.append(btn_wrap)

    return {
        "type": "Container",
        "styles": {
            "flex-direction": "row",
            "align-items": "center",
            "background-color": C_INNER,
            "border-radius": "12dp",
            "padding": "10dp",
            "margin-top": "8dp",
        },
        "items": row_items,
    }


def _room_card(room: dict, *, stacked: bool = False) -> dict:
    """一张房间卡片。stacked=True 表示它是同一列里纵向堆叠的（除第一张外）。"""
    items: list[dict] = [
        _text(room["name"], "24dp", C_TEXT, **{"margin-bottom": "8dp"}),
    ]

    if room.get("sensors"):
        row = {
            "type": "Container",
            "styles": {"flex-direction": "row"},
            "items": [
                _sensor_tile(s["label"], s["value"]) for s in room["sensors"]
            ],
        }
        items.append(row)

    for dev in room.get("devices", []):
        items.append(_device_row(room["name"], dev))

    if not room.get("sensors") and not room.get("devices"):
        items.append(_text("该区域未发现实体", "15dp", C_SUB))

    styles: dict = {
        "flex": 1,
        "flex-direction": "column",
        "background-color": C_CARD,
        "border-radius": "16dp",
        "padding": "14dp",
    }
    if stacked:
        styles["margin-top"] = "10dp"
    else:
        styles["margin-left"] = "10dp"

    return {"type": "Container", "styles": styles, "items": items}


def _stack(rooms: list[dict]) -> dict:
    """一列里纵向堆叠多张房间卡片（各占一半高度）。"""
    return {
        "type": "Container",
        "styles": {"flex": 1, "flex-direction": "column", "margin-left": "10dp"},
        "items": [
            _room_card(r, stacked=(i > 0)) for i, r in enumerate(rooms)
        ],
    }


# ────────────────────────── 整页 ──────────────────────────

def build_document(
    rooms: list[dict], *, clock: str = "", refresh_ms: int = DEFAULT_REFRESH_MINUTES * 60000
) -> dict:
    """构建 DPL 2.0 文档。rooms 由 __init__.py 组装。

    refresh_ms > 0 时挂一个定时器，每 refresh_ms 毫秒自动向服务端拉一次新数据。
    """
    header = {
        "type": "Container",
        "styles": {
            "flex-direction": "row",
            "align-items": "center",
            "height": "44dp",
            "margin-bottom": "6dp",
        },
        "items": [
            {
                "type": "Container",
                "styles": {
                    "flex": 1,
                    "flex-direction": "row",
                    "align-items": "center",
                },
                "items": [_text(f"家庭面板 {clock}".strip(), "22dp", C_TEXT)],
            },
            button(
                "btn_refresh",
                "刷新",
                ["refresh", "", ""],
                bg=C_GHOST,
                width="70dp",
            ),
        ],
    }

    # 单行三列：每列从上到下贯通。
    # 前两列各放 1 个房间；第 3 个及以后的房间，纵向堆叠在最右一列里（各占一半高）。
    if len(rooms) <= 3:
        columns = [_room_card(r) for r in rooms]
    else:
        columns = [
            _room_card(rooms[0]),
            _room_card(rooms[1]),
            _stack(rooms[2:]),
        ]

    rows = [
        {
            "type": "Container",
            "styles": {"flex-direction": "row", "flex": 1},
            "items": columns,
        }
    ]
    if not columns:
        rows = [{"type": "Container", "styles": {"flex": 1}, "items": []}]

    cards = {
        "type": "Container",
        "styles": {"flex-direction": "column", "flex": 1},
        "items": rows,
    }

    footer = {
        "type": "Container",
        "styles": {"height": "24dp", "margin-top": "6dp"},
        "items": [
            _text("点按钮控设备 · 也可直接说「打开客厅空调」", "12dp", C_SUB)
        ],
    }

    return {
        "type": "DPL",
        "version": "2.0",
        "duration": PAGE_DURATION,
        "renderConfig": {"viewport": {"width": 960, "height": 562}},
        "mainTemplate": {
            "parameters": ["payload"],
            "items": [
                {
                    "type": "Container",
                    "styles": {
                        "flex": 1,
                        "flex-direction": "column",
                        "background-color": C_BG,
                        "padding": "12dp",
                    },
                    "items": [header, cards, footer]
                    + ([_refresh_timer(refresh_ms)] if refresh_ms >= 1000 else []),
                }
            ],
        },
    }


def render_directive(document: dict, *, token: str) -> dict:
    """包装成 DPL.RenderDocument 指令。"""
    return {
        "type": "DPL.RenderDocument",
        "token": token,
        "document": document,
    }


def build_minimal_document(*, clock: str = "") -> dict:
    """最小化 DPL：只有一行文字。

    用来二分「DPL 到底能不能在这台设备上渲染」——
    如果连这个都不显示，就不是面板文档的问题，而是技能/设备侧没启用 DPL。
    """
    return {
        "type": "DPL",
        "version": "2.0",
        "duration": PAGE_DURATION,
        "renderConfig": {"viewport": {"width": 960, "height": 562}},
        "mainTemplate": {
            "parameters": ["payload"],
            "items": [
                {
                    "type": "Container",
                    "styles": {
                        "flex": 1,
                        "justify-content": "center",
                        "align-items": "center",
                        "background-color": "#0d1117",
                    },
                    "items": [
                        {
                            "type": "Text",
                            "props": {"text": f"HELLO DPL {clock}".strip()},
                            "styles": {"font-size": "48dp", "color": "#ffffff"},
                        }
                    ],
                }
            ],
        },
    }


def build_response(document: dict, *, speech: str, token: str) -> dict:
    """完整的技能响应体。speech 为空时不带 outputSpeech —— 静默刷新。"""
    resp: dict = {
        "directives": [render_directive(document, token=token)],
        "shouldEndSession": False,
        "expectSpeech": False,
    }
    if speech:
        resp["outputSpeech"] = {"type": "PlainText", "text": speech}
    return {"version": "2.0", "response": resp}
