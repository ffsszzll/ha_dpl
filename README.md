# ha_dpl — 小度有屏技能（DPL 2.0）的 Home Assistant 面板

把 **百度小度智能屏/在家系列** 的 7 寸屏变成 Home Assistant 的墙面看板：显示温湿度、PM2.5、设备状态，点按钮直接控设备，支持定时自动刷新。

- 不刷机、不装 App，只用 DuerOS 官方开放平台能力
- 前端是 DPL 2.0 卡片（960×562 逻辑分辨率），不是完整 Lovelace
- 组件自带 HTTP 端点，作为「自定义技能」的 WebService（一个域名就够用）

## 效果

![小度在家 7 寸屏上的家庭看板](docs/panel.jpg)

> 小度在家 NV5001（7 寸屏）上的实拍：三列布局 —— 客厅 / 主卧整列，门厅与书房上下叠在第三列；温湿度、PM2.5 用深黄标签，设备开着时状态文字变红，点按钮直接控 HA 里的设备。

![架构](docs/architecture.png)

## 前置条件

1. 小度设备（如 **NV5001 / 小度在家**），设备登录的百度账号与开发者账号一致
2. HA 能被公网 **HTTPS** 访问（受信任证书；端口 443 最省事）
3. 已在 <https://dueros.baidu.com/dbp> 完成开发者认证，并创建一个 **自定义技能**（应用场景选「有屏场景」）

## 安装

### HACS（自定义存储库）

1. HACS → 右上角 `⋮` → **自定义存储库**
2. 添加 `https://github.com/ffsszzll/ha_dpl`，类别选 **Integration**
3. 搜索 `ha_dpl` → 下载 → **重启 HA**

### 手动安装

把本仓库 4 个文件放到 `/config/custom_components/ha_dpl/`：

```
/config/custom_components/ha_dpl/
├── manifest.json
├── const.py
├── dpl.py
└── __init__.py
```

重启 HA。

## 配置（`configuration.yaml`）

```yaml
ha_dpl:
  secret: "换成你自己的32位随机串"
  refresh_minutes: 5        # 自动刷新间隔（分钟），0 = 关闭
  rooms:
    - name: 客厅
      sensors:
        - entity_id: sensor.livingroom_temperature
          label: 温度
        - entity_id: sensor.livingroom_humidity
          label: 湿度
      devices:
        - entity_id: climate.livingroom_ac
          label: 客厅空调
        - entity_id: fan.livingroom_fresh
          label: 客厅新风机
    - name: 主卧
      sensors:
        - entity_id: sensor.bedroom_temperature
          label: 温度
      devices:
        - entity_id: climate.bedroom_ac
          label: 主卧空调
    - name: 门厅
      sensors: []
      devices:
        - entity_id: switch.tank_light
          label: 鱼缸灯光
    - name: 书房
      sensors: []
      devices:
        - entity_id: switch.study_lamp
          label: 书房台灯
```

### 配置项

| 字段 | 说明 |
|---|---|
| `secret` | 必填，≥8 位，端点 `/api/ha_dpl/<secret>` 的凭证 |
| `refresh_minutes` | 可选，默认 5；填 `0` 关闭自动刷新 |
| `rooms[].name` | 房间名（同时用作 HA 区域名，用于自动发现） |
| `rooms[].sensors` | **不写** = 按区域自动发现（device_class 为 temperature/humidity 的各取 1 个）；**写 `[]`** = 不显示也不发现；写列表 = 显式指定 |
| `rooms[].devices` | 同上；支持 `climate.*`、`fan.*`、`switch.*`、`light.*` |
| `entity_id` / `label` | 实体的显示名，不写用 `friendly_name` |

## DuerOS 侧配置

1. 创建 **自定义技能**（自定义 → 从头开始）：技能名称 / 调用名称（2~15 字，不含「小度」）→ **应用场景：有屏场景**
2. 交互模型 → 新建意图 `refresh`，语料 `刷新`、`刷新面板`；**技能回复勾「服务配置满足」**（默认的「自定义回复」不会请求你的服务）
3. 配置服务 → 服务部署选 **Web Service**：
   - 部署地址：`https://你的域名/api/ha_dpl/<secret>`
   - 是否回调：**不回调**
4. 真机调试：说 **「小度小度，打开技能调试模式」**，再说 **「小度小度，打开<调用名称>」**

> 模拟测试里只显示 cards 卡片是正常现象——模拟器不支持完整 DPL，真机才看得到面板。

## 调试

- 浏览器打开 `https://你的域名/api/ha_dpl/<secret>` → 直接返回当前会渲染的 DPL 文档 JSON
- HA 日志搜 `ha_dpl`：`收到请求 type=...`（WARNING 级，便于排查）

## 已知限制

- DPL 文档体积上限 24KB，建议 `rooms` ≤ 4 个
- 唤醒词 / ASR / 音频 DSP 属于硬件与 DuerOS，无法替换
- 需要发布上线给他人使用时，还要过 DuerOS 备案/审核（个人开发者目前只有「ICP 备案核验」，无新增入口）

## 许可

MIT
