# YouTube / Zoom 中文视频 → 实时英译 → EXMAX EX-938T 发射器配置指南（macOS & Windows）

> **适用场景**：在同一台笔记本电脑上播放 **YouTube** 或 **Zoom** 中文讲道/教学视频，通过本系统实时同声传译为美式英语，再经由电脑 **3.5mm 音频接口** 输出到 **EXMAX EX-938T** 无线同传发射器，供佩戴 Receiver 耳机的英文听众收听（同时可按需开启模式 2 手机扫码收听）。

---

## 整体信号流向

```mermaid
flowchart LR
    Src["YouTube / Zoom\n(中文原声)"] --> Bus["虚拟声卡总线\nmacOS: BlackHole 2ch\nWindows: VB-Cable"]
    Bus -.->|"可选：需要现场外放中文时"| Hall["现场中文音响\n(HDMI 大屏 / USB 音箱)\n切勿包含 3.5mm 耳机孔"]
    Bus --> App["Chrome / Edge 翻译控制台\n输入源 = 虚拟声卡\n✅ 勾选「调音台直连纯净模式」"]
    App --> Jack["同传独立输出设备\n电脑 3.5mm 耳机孔\n(仅输出纯净英文)"]
    Jack --> Tx["EXMAX EX-938T 发射器\n(必须插 AUX 口，MIC 口空置)"]
    Tx --> Rx["无线 Receiver 耳机\n(纯英文同传)"]
    App -.->|"可选：模式 2"| Phones["会众手机 /listen\n(Wi-Fi / 5G 同步收听)"]
```

---

## 一、通用硬件接线规范（macOS & Windows 必看）

EXMAX EX-938T 发射器顶部有两个 3.5mm 接口：**`MIC`**（麦克风电平）和 **`AUX`**（线路电平）。

1. **必须插 `AUX` 口**：用一根 **3.5mm 公对公三段式（TRS）音频线**，一端插笔记本电脑 3.5mm 耳机孔，另一端**必须插入 EX-938T 顶部的 `AUX` 口**。
   - ❌ 严禁插到 `MIC` 口（电脑输出电平远高于麦克风电平，插 `MIC` 会导致严重破音、电流杂音）。
2. **`MIC` 口必须空置**：EX-938T 官方不支持 `MIC` 与 `AUX` 同时输入，混插会导致失真。
3. **音量防削波设置**：
   - 将电脑 3.5mm 输出音量先设在 **60%–75%**（切勿直接拉满 100% 导致发射器过载削波）；
   - 网页控制台「同传输出音量」保持 **100%**；
   - 自己戴一个 Receiver 耳机试听，确认清晰、无破音、无底噪后再交给会众。
4. **必须使用 Chrome 或 Edge 浏览器**：
   - 本系统的「独立指定同传语音输出设备」依赖 Chromium 的 `setSinkId` 能力；**Safari 和 Firefox 无法单独指定输出到 3.5mm 接口**。

---

## 二、macOS 版完整配置步骤

### 第 1 步：安装免费虚拟声卡 `BlackHole 2ch`
1. 前往官网下载 **BlackHole 2ch** 安装包（`.pkg`）：https://existential.audio/blackhole/
2. 双击 `.pkg` 按提示输入管理员密码完成安装。
3. 打开 **系统设置 → 声音**，确认输入与输出列表中都出现了 **`BlackHole 2ch`**（若未立即出现，重启 Mac 即可）。
4. **重启 Chrome / Edge**，让浏览器识别新声卡。

### 第 2 步：配置 macOS 声音路由（按现场需求三选一）

> **MacBook 物理特性提醒**：MacBook 的 3.5mm 孔插上线后，系统会自动禁用机身自带扬声器（原「内置扬声器」会切换为「外置耳机」）。因此如果大堂**同时需要外放中文原声**，中文外放必须走 **HDMI 大屏/音响、蓝牙音箱或外接 USB 声卡**，把 3.5mm 耳机孔完全专留给 EX-938T。

- **场景 A：只播 Zoom，大堂不需要电脑外放中文（最简单）**
  - 打开 **Zoom → 设置 → 音频 → 扬声器（Speaker）** → 选择 **`BlackHole 2ch`**。
  - macOS 系统默认输出保持不变即可。
- **场景 B：播 YouTube（或 Zoom），大堂不需要电脑外放中文**
  - 打开 **系统设置 → 声音 → 输出** → 选择 **`BlackHole 2ch`**。
- **场景 C：播 YouTube 或 Zoom，且大堂需要通过 HDMI / 外接音响同步外放中文**
  1. 用 Spotlight 搜索并打开自带应用 **「音频 MIDI 设置」（Audio MIDI Setup）**。
  2. 点击左下角 **`+` → 创建多输出设备（Create Multi-Output Device）**。
  3. 在右侧设备列表中**只勾选两项**：
     - ✅ **`BlackHole 2ch`**（送给同声传译）
     - ✅ **`HDMI / 外接音响 / USB 声卡`**（送给大堂中文外放，如出现时钟漂移可勾选「漂移校正」）
     - ❌ **绝对不要勾选 `外置耳机 (External Headphones)`**（否则中文原声会直接串进英文无线耳机！）。
  4. 打开 **系统设置 → 声音 → 输出**，选中刚刚建好的 **「多输出设备」**（使用 Zoom 时，Zoom 扬声器选「与系统相同」即可）。

### 第 3 步：防干扰设置（强烈建议）
- 开启 macOS **勿扰模式 / 专注模式**；
- 打开 **系统设置 → 声音 → 提示音音量** 拉到 **0%**，防止微信或系统「叮咚」声触发误翻译或传入耳机。

### 第 4 步：在 macOS 上一键安装并启动服务
如果是**全新 Mac 电脑**（兼容 Apple Silicon M 系列与 Intel 芯片），打开终端粘贴运行下面这一行命令即可全自动装好环境、`cloudflared`（5G 穿透）和桌面双击图标：

```bash
curl -fsSL https://raw.githubusercontent.com/boyang0830/sermon-live-translator/main/install-macos.sh | bash
```

安装完成后，直接**双击桌面上的 `Sermon Live Translator.command` 图标**（或在项目目录运行 `./start.sh`），会自动启动服务并打开 Chrome / Edge。
> 首次在新电脑运行时，在网页左下角「模型参数、API Key 与术语/口译规则设置」中填入 `DASHSCOPE_API_KEY` / `GEMINI_API_KEY`（填入后会自动保存到本地 `.env`）。

用 **Chrome / Edge** 打开 `http://127.0.0.1:8765`：
1. 翻译方向选 **`中文 → 英文`**；
2. 点击 **「刷新设备」**；
3. **输入源**：选 **`BlackHole 2ch`**；
4. **调音台直连纯净模式**：✅ **必须勾选**；
5. **同传语音输出设备**：选 **`外置耳机 (External Headphones)`**；
6. 播放视频并点击 **「开始实时翻译」**，观察输入电平条在 30%–80% 之间正常跳动即可。

---

## 三、Windows 版完整配置步骤（Windows 10 / 11）

### 第 1 步：安装免费虚拟声卡 `VB-Cable`
1. 前往官网下载 **VB-Cable Virtual Audio Device**（免费）：https://vb-audio.com/Cable/
2. 解压下载的 `.zip` 压缩包，找到 **`VBCABLE_Setup_x64.exe`**。
3. **右键 → 以管理员身份运行** → 点击 **Install Driver** → 安装完成后**重启电脑**。
4. 重启后，Windows 中会新增两个虚拟设备：
   - 播放设备：**`CABLE Input (VB-Audio Virtual Cable)`**（用来接收 YouTube/Zoom 的中文声音）
   - 录制设备：**`CABLE Output (VB-Audio Virtual Cable)`**（用来送进同声传译网页的输入源）

### 第 2 步：配置 Windows 声音路由（按现场需求三选一）

- **场景 A：只播 Zoom，大堂不需要电脑外放中文（最简单）**
  - 打开 **Zoom → 设置 → 音频 → 扬声器** → 选择 **`CABLE Input (VB-Audio Virtual Cable)`**。
- **场景 B：播 YouTube，大堂不需要电脑外放中文**
  - 方式 1（全局）：点击任务栏右下角音量图标，将 Windows 输出设备切为 **`CABLE Input (VB-Audio Virtual Cable)`**。
  - 方式 2（仅指定播放 YouTube 的浏览器，更干净）：
    - 用 **Firefox 或 Edge** 放 YouTube，用 **Chrome** 开翻译控制台；
    - 打开 **Windows 设置 → 系统 → 声音 → 音量合成器（应用音量和设备首选项）**，只把放 YouTube 的那个浏览器输出设为 **`CABLE Input`**。
- **场景 C：播 YouTube 或 Zoom，且大堂需要同步外放中文原声（Windows 原生支持，无需额外装软件！）**
  1. 按场景 A 或 B，将 YouTube / Zoom 的中文输出设为 **`CABLE Input`**；
  2. 按 **`Win + R`**，输入 `mmsys.cpl` 回车，打开经典「声音」窗口；
  3. 切到 **「录制（Recording）」** 标签页 → 双击 **`CABLE Output (VB-Audio Virtual Cable)`**；
  4. 切到 **「侦听（Listen）」** 标签页：
     - 勾选 ✅ **「侦听此设备（Listen to this device）」**；
     - 在 **「通过此设备播放」** 下拉菜单中，选择大堂放中文的设备（如 **`HDMI 大屏 / USB 外接音箱`**）；
     - ❌ **绝对不要选择 3.5mm 耳机孔**（否则中文会串进 EX-938T 英文发射器！）；
  5. 点击 **确定** 保存。

### 第 3 步：Windows 专属避坑设置（非常关键！）
1. **关闭 Zoom 自动压低音量**：
   - 按 `Win + R` 输入 `mmsys.cpl` → 切到 **「通信（Communications）」** 标签页 → 选择 ✅ **「不执行任何操作（Do nothing）」** → 确定。（否则一开 Zoom，Windows 会把翻译输出音量自动压低 80%！）
2. **关闭 3.5mm 口音频增强**：
   - 在 `mmsys.cpl` → **「播放」** 标签页 → 双击你的 3.5mm 耳机设备（通常叫 `Headphones` 或 `Realtek(R) Audio`）→ 关闭「空间音效 / 音频增强」。
3. **检查麦克风权限**：
   - 打开 **Windows 设置 → 隐私和安全性 → 麦克风**，确保已开启「麦克风访问权限」和「允许桌面应用访问麦克风」。
4. **防提示音串入**：
   - 在 `mmsys.cpl` → **「声音」** 标签页将声音方案设为 **「无声」**，并开启 Windows **勿扰模式 / 专注助手**。

### 第 4 步：在 Windows 上一键安装并启动服务
如果是**全新 Windows 电脑**（未装 Python / Git），按 `Win + X` 打开 PowerShell，运行这一行命令即可全自动装好 Python 3.12、全部依赖、`cloudflared`（5G 穿透）和桌面快捷方式：

```powershell
irm https://raw.githubusercontent.com/boyang0830/sermon-live-translator/main/install-windows.ps1 | iex
```

安装完成后，直接**双击桌面上的 `Sermon Live Translator` 图标**（或项目目录内的 `start.bat`），会自动启动服务并打开 Chrome / Edge（首次运行如弹出 Windows 防火墙提示，请点击「允许访问」）。

用 **Chrome / Edge** 打开 `http://127.0.0.1:8765`：
1. 翻译方向选 **`中文 → 英文`**；
2. 点击 **「刷新设备」**；
3. **输入源**：选 **`CABLE Output (VB-Audio Virtual Cable)`**；
4. **调音台直连纯净模式**：✅ **必须勾选**；
5. **同传语音输出设备**：选 **3.5mm 耳机孔**（如 `Headphones (Realtek(R) Audio)`）；
6. 播放视频并点击 **「开始实时翻译」**，戴上 EX-938 Receiver 试听确认即可。

---

## 四、常见故障速查表

| 现象 | 常见原因 | 解决方法 |
| --- | --- | --- |
| 翻译台输入电平一直是 `0%` | 视频音频没送到虚拟声卡，或选错了输入源 | macOS 确认输出是 `BlackHole 2ch`（或多输出含它）、输入选 `BlackHole 2ch`；Windows 确认播放端是 `CABLE Input`、翻译台输入选 `CABLE Output` |
| Receiver 耳机里同时听到中文和英文 | 中文输出设备错误地包含了 3.5mm 耳机孔 | 检查「多输出设备」（macOS）或 `CABLE Output` 侦听设备（Windows），确保**没有勾选 3.5mm 耳机孔** |
| EX-938T 发射出来的声音破音、沙沙响或失真 | 线插进了 `MIC` 口，或电脑音量推到 100% 过载 | 改插 EX-938T 顶部的 **`AUX`** 口，拔掉 `MIC` 口任何插头，将电脑 3.5mm 音量降到 **60%–70%** |
| 翻译声音断断续续、吃字 | 未勾选「调音台直连纯净模式」 | 务必勾选网页上的 ✅ **「调音台直连纯净模式」**，关闭浏览器的回声消除与自动降噪 |
| 网页下拉菜单里看不到「同传语音输出设备」 | 使用了 Safari 或 Firefox | 改用 **Google Chrome** 或 **Microsoft Edge** 打开 `http://127.0.0.1:8765` |
| Windows 打开 Zoom 后英文翻译声音骤降 | Windows 默认开启了「通信自动降音 80%」 | 打开 `mmsys.cpl` →「通信」→ 选 **「不执行任何操作」** |
| 电脑本身没声音听不到中文 | 正常现象（中文被完全导向虚拟声卡） | 若需现场外放中文，请按「场景 C」配置多输出（macOS）或侦听（Windows）到 HDMI / 外接音箱 |
