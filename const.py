"""常量与配置结构。"""
from __future__ import annotations

DOMAIN = "ha_dpl"

# 配色
C_BG = "#0d1117"
C_CARD = "#161b22"
C_INNER = "#1b2230"
C_SUB = "#8b949e"
C_TEXT = "#e6edf3"
C_YELLOW = "#d4a017"   # 传感器标签（温度/湿度/PM2.5）深黄色
C_BLUE = "#2563eb"
C_GREEN = "#1f7a4d"
C_RED = "#b23b3b"
C_ON = "#e5534b"   # 设备「开着」的状态文字（比按钮红更亮，深色底上够清晰）
C_GHOST = "#30363d"

# 空调状态中文映射
CLIMATE_STATE = {
    "off": "关",
    "cool": "制冷",
    "heat": "制热",
    "auto": "自动",
    "dry": "除湿",
    "fan_only": "送风",
    "heat_cool": "冷暖",
}

# 设备类型 -> 中文标签
DEVICE_LABEL = {
    "climate": "空调",
    "fan": "新风机",
    "switch": "开关",
}

# 页面停留时长（毫秒）——「无交互超时退出时间」，DPL 默认只有 30 秒
PAGE_DURATION = 1800000  # 30 分钟

# 定时自动刷新：Timer 组件每 N 毫秒向服务端发一次 SendEvent
REFRESH_TIMER_ID = "timer_auto_refresh"
DEFAULT_REFRESH_MINUTES = 5
