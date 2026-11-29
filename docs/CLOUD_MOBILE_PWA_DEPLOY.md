# 小型聚会无电脑方案：云端部署 + 手机免安装 PWA（iPhone / Android 通用）

> **适用场景**：家庭查经、3–5 人小组聚会、探访或户外团契，现场**没有电脑**——只需把**一部手机放在桌子中间**作为「主持手机 (`/host`)」，同桌的 3–5 位弟兄姊妹用手机扫码（或点群里分享链接）进入「听众端 (`/listen`)」戴耳机收听实时英文同传 + 单句聚焦字幕。全程仅消耗 **1 路 API 费用**，免 App Store 上架审核，支持 iPhone & Android。

---

## 整体架构

```text
桌中间 1 部主持手机 (/host, 静音防啸叫)
   └── 16kHz 麦克风语音 ──▶ 云端 HTTPS 服务 (Render / Railway / Fly.io)
                               ├──▶ Qwen3.8 LiveTranslate / Gemini 3.5 (仅 1 路 API)
                               └──▶ BroadcastHub 1 对 N 广播
                                      ├──▶ 组员手机 1 (/listen + 耳机)
                                      ├──▶ 组员手机 2 (/listen + 耳机)
                                      └──▶ 组员手机 3–5 (/listen + 耳机)
```

---

## 一、云端一键部署（推荐 Hugging Face Spaces 免费 2 核 16G）

### 方案 1：Hugging Face Spaces（免费 Docker 空间 · 2 核 CPU + 16 GB 内存 · 免信用卡，强烈推荐）
1. 注册并登录 [Hugging Face](https://huggingface.co/)（完全免费，无需绑定信用卡）。
2. 访问 https://huggingface.co/new-space 新建一个 Space：
   - **Space name**：例如 `sermon-live`
   - **License**：`mit`
   - **Select the Space SDK**：选 **`Docker`** → 模板选 **`Blank`**
   - **Space hardware**：保持默认 **`CPU basic · 2 vCPU · 16 GB · FREE`**
   - **Visibility**：选 **Public**（Space 必须是 Public 才能免登录让组员手机直接扫码访问 `/listen`；主持台 `/host` 靠 `HOST_PIN` 密码保护，API Key 放在加密的 Secrets 里，外人绝对看不到！）
   - 点 **Create Space**。
3. 在新建的 Space 网页里点击 **Files → + Contribute → Create a new file**，文件名填 **`Dockerfile`**，粘贴以下 8 行代码（直接从 GitHub 拉取最新代码，无需本地 `git push`，也无需修改 `README.md` 端口）：
   ```dockerfile
   FROM python:3.11-slim
   RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
   WORKDIR /app
   RUN git clone --depth 1 https://github.com/boyang0830/sermon-live-translator.git .
   RUN pip install --no-cache-dir -r requirements.txt && mkdir -p /app/logs && chmod -R 777 /app/logs
   ENV HOST=0.0.0.0 PORT=7860 PYTHONUNBUFFERED=1
   EXPOSE 7860
   CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "7860", "--proxy-headers", "--forwarded-allow-ips=*"]
   ```
   点击底部 **Commit new file to main**（如果 GitHub 仓库设为 Private，可改在本地终端 `git push` 到 HF Space 并在 Space 的 `README.md` 顶部加 `app_port: 8765`）。
4. 在 HF Space 网页点击右上角 **Settings → Variables and secrets → New secret**，逐个添加：
   - **`HOST_PIN`** = 你自己定一个主持口令（例如 `882026`）
   - **`GEMINI_API_KEY`** = 你的 Google AI Studio Key（北美/欧洲云端推荐首选 Gemini 3.5，零跨洋卡顿）
   - **`DASHSCOPE_API_KEY`** = 你的阿里云百炼 Key（可选）
   - **`DASHSCOPE_WORKSPACE_ID`** = 你的百炼业务空间 ID（可选）
5. 等待约 2 分钟顶部变成绿色 **Running**，用手机打开**直连独立域名**（**不要**用带 `huggingface.co/spaces/...` 外壳的预览页，否则 iframe 会限制麦克风和 Cookie！）：
   - 主持手机（放桌中间）：`https://<你的HF用户名>-sermon-live.hf.space/host`
   - 听众手机（3–5 人扫码）：`https://<你的HF用户名>-sermon-live.hf.space/listen`

---

### 方案 2：Render.com 一键部署（纯网页操作，零命令行）
1. 注册并登录 [Render](https://render.com/)，关联你的 GitHub 账号。
2. 点击 **New + → Blueprint**，选择仓库 **`boyang0830/sermon-live-translator`**（仓库根目录已自带 `render.yaml` 与 `Dockerfile`）。
3. 在弹出的环境变量表单中填入：
   - **`HOST_PIN`**（必填！例如 `882026`）：手机打开 `/host` 时输入的主持人口令，防止外人使用你的 API 额度；
   - **`DASHSCOPE_API_KEY`**（使用 Qwen3.8 必填）与 **`DASHSCOPE_WORKSPACE_ID`**；
   - **`GEMINI_API_KEY`**（使用 Gemini 3.5 必填）；
   - **`LISTENER_PIN`**（可选，留空表示组员扫码免密直进）。
4. 点击 **Apply**，等待约 2 分钟构建完成，你会获得一个**永久免费 HTTPS 网址**，例如：
   - 主持手机入口：`https://sermon-live-translator.onrender.com/host`
   - 听众手机入口：`https://sermon-live-translator.onrender.com/listen`（访问根路径 `/` 也会自动跳到 `/listen`）

> **小提示**：Render 免费套餐闲置 15 分钟后会休眠，下次聚会前提前 30 秒打开一次 `/host` 即可自动唤醒；如果想零休眠，可升级 Render Starter（\$7/月）或改用下方 **Fly.io**（1–2 秒极速冷启动，按实际运行秒数计费，每月不到 \$1）。

---

### 方案 2：Fly.io 部署（极速唤醒 + 可选离教会最近的机房）
仓库已内置 [fly.toml](../fly.toml)（默认 `ord` 芝加哥机房，美国中部访问 Gemini 极低延迟；如在亚洲可改为 `sin` 新加坡）。

```bash
# 1. 安装 flyctl 并登录
brew install flyctl   # 或 Windows: iwr https://fly.io/install.ps1 -useb | iex
fly auth login

# 2. 在项目目录创建应用并部署
cd sermon-live-translator
fly launch --copy-config --no-deploy

# 3. 安全写入云端密钥（不会写入代码）
fly secrets set \
  HOST_PIN="你的主持人口令" \
  DASHSCOPE_API_KEY="你的百炼Key" \
  DASHSCOPE_WORKSPACE_ID="你的业务空间ID" \
  GEMINI_API_KEY="你的GeminiKey"

# 4. 一键发布上线
fly deploy
```

发布完成后即可得到固定 HTTPS 地址：`https://<你的应用名>.fly.dev/host` 与 `/listen`。

---

### 方案 3：Railway.app 部署
1. 登录 [Railway](https://railway.app/) → **New Project → Deploy from GitHub repo** → 选中 `sermon-live-translator`（自动识别 `Dockerfile`）。
2. 在 **Variables** 里添加 `HOST_PIN`、`DASHSCOPE_API_KEY`、`GEMINI_API_KEY` 等。
3. 在 **Settings → Networking → Generate Domain** 生成 HTTPS 公网域名即可。

---

## 二、把网页变成手机桌面「App」（免安装 PWA）

### 主持手机（带领人操作一次即可）
- **iPhone (Safari)**：
  1. 用 Safari 打开 `https://你的云端域名/host`；
  2. 点击底部中间的 **分享按钮（方框向上箭头）** → 往下滑点击 **「添加到主屏幕」** → 点右上角「添加」；
  3. 桌面会出现 **「同传主持」** 图标，点开即全屏 App 体验（首次输入 `HOST_PIN` 后会记住登录 7 天）。
- **Android (Chrome)**：
  1. 用 Chrome 打开 `https://你的云端域名/host`；
  2. 点击右上角 **三个点菜单** → **「安装应用 / 添加到主屏幕」**。

### 听众手机（3–5 位组员）
- 直接用手机相机扫主持手机屏幕上的二维码（或点微信/WhatsApp 群里分享的链接）打开 `/listen`，点击 **「点击开启实时语音播报 / Tap to Start Live Audio」** 即可。
- 经常参加聚会的组员同样可以把 `/listen`「添加到主屏幕」，以后每次聚会直接点桌面 **「同声传译」** 图标秒进！

---

## 三、3–5 人小型聚会桌面摆位与防啸叫技巧

1. **手机摆放**：将主持手机平放在餐桌/茶几**正中央**，麦克风朝向主讲人，尽量远离空调出风口和翻书拍桌位置。
2. **默认静音防啸叫**：`/host` 页面默认关闭主持手机本机外放（仅将译文广播给扫码听众），**千万不要**在未插耳机时勾选「本机耳机监听」，否则手机外放英文会立刻被自己麦克风录回去造成回声循环。
3. **快速拉人进房**：
   - 方式 A：点主持台上的 **「放大二维码」**，举起手机让同桌 3–5 个人扫一下；
   - 方式 B：点 **「分享链接」**，直接调用系统分享面板把收听网址甩进小组微信/WhatsApp 群，组员点链接直接戴耳机听。
4. **保持常亮**：开播后页面会自动申请屏幕常亮（Wake Lock）；如果聚会超过 1 小时，建议主持手机插上充电宝。
5. **模型选择建议**：
   - **美国/海外小组**：部署在北美机房（如 `ord` / Oregon）+ 选用 **`Gemini 3.5 Live Translate`**，延迟极低且支持自动分段和讲道上下文预热；
   - **中国大陆/新加坡小组**：选用 **`Qwen3.8 LiveTranslate`**（自动实时声音复刻 + 神学术语词典）。
