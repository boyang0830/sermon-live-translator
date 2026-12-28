"""Tests for Sermon Live Translator backend (Qwen3.8 default + Gemini Live)."""

from starlette.testclient import TestClient

import server


def test_health_and_config_endpoints():
    client = TestClient(server.app)

    res_health = client.get("/api/health")
    assert res_health.status_code == 200
    assert res_health.json() == {"status": "ok"}

    res_cfg = client.get("/api/config")
    assert res_cfg.status_code == 200
    data = res_cfg.json()
    assert data["default_model"] == "qwen3.8-livetranslate-flash-realtime"
    assert data["default_direction"] == "zh-en"
    assert data["default_dashscope_region"] == "cn-beijing"
    assert "Christian church sermon" in data["default_rules"]

    model_ids = [m["id"] for m in data["models"]]
    assert model_ids == [
        "qwen3.8-livetranslate-flash-realtime",
        "gemini-3.5-live-translate-preview",
    ]
    assert data["defaults"]["qwen_voice_mode"] == "clone_once"
    voice_ids = [v["id"] for v in data["qwen_voice_modes"]]
    assert voice_ids[0] == "clone_once"
    assert "tina" in voice_ids
    assert "custom" in voice_ids

    directions = {d["id"]: d for d in data["directions"]}
    assert directions["zh-en"]["target_language_code"] == "en"
    assert directions["zh-en"]["qwen_target_language_code"] == "en"
    assert directions["en-zh"]["target_language_code"] == "zh-Hans"
    assert directions["en-zh"]["qwen_target_language_code"] == "zh"
    assert "称义=justification" in directions["zh-en"]["default_glossary"]
    assert "justification=称义" in directions["en-zh"]["default_glossary"]


def test_homepage_and_static_assets_served():
    client = TestClient(server.app)

    res_home = client.get("/")
    assert res_home.status_code == 200
    assert "教会主日同声传译台" in res_home.text
    assert 'id="paneSplitter"' in res_home.text
    assert 'id="dashscopeRegionSelect"' in res_home.text
    assert 'id="glossaryInput"' in res_home.text

    for path in (
        "/static/styles.css",
        "/static/app.js",
        "/static/audio-player.js",
        "/static/audio-capture-worklet.js",
        "/static/qwen-webrtc.js",
    ):
        res = client.get(path)
        assert res.status_code == 200, f"Expected 200 for {path}"


def test_qwen_ws_url_and_session_update_and_glossary():
    # Default workspace Beijing & Singapore URLs
    assert (
        server.build_qwen_ws_url("cn-beijing")
        == "wss://dashscope.aliyuncs.com/api-ws/v1/realtime?model=qwen3.8-livetranslate-flash-realtime"
    )
    assert (
        server.build_qwen_ws_url("ap-southeast-1")
        == "wss://dashscope-intl.aliyuncs.com/api-ws/v1/realtime?model=qwen3.8-livetranslate-flash-realtime"
    )
    # Dedicated sub-workspace URL
    assert (
        server.build_qwen_ws_url("cn-beijing", workspace_id="llm-abc123")
        == "wss://llm-abc123.cn-beijing.maas.aliyuncs.com/api-ws/v1/realtime?model=qwen3.8-livetranslate-flash-realtime"
    )

    # Glossary parsing supports multiple user-friendly formats
    phrases = server.parse_glossary_phrases(
        "称义=justification\n成圣 -> sanctification\n主题：罗马书第八章\n圣灵 (the Holy Spirit), 恩典 (grace)",
        "阿们: Amen",
    )
    assert phrases["称义"] == "justification"
    assert phrases["成圣"] == "sanctification"
    assert phrases["圣灵"] == "the Holy Spirit"
    assert phrases["恩典"] == "grace"
    assert phrases["阿们"] == "Amen"
    assert "主题" not in phrases

    # session.update default voice must be real-time one-time voice cloning (clone_once)
    upd_default = server.build_qwen_session_update(
        direction="zh-en", phrases={"称义": "justification"}
    )
    assert upd_default["type"] == "session.update"
    assert upd_default["session"]["voice"] == "default"
    assert upd_default["session"]["enable_voice_clone"] is True
    assert upd_default["session"]["voice_clone_options"] == {"frequency": "once"}
    assert upd_default["session"]["translation"]["language"] == "en"
    assert upd_default["session"]["translation"]["corpus"]["phrases"] == {"称义": "justification"}
    td = upd_default["session"]["audio"]["input"]["turn_detection"]
    assert td["type"] == "server_vad"
    assert td["threshold"] == 0.2
    assert td["silence_duration_ms"] == 500
    assert td["interrupt_response"] is False

    # session.update payload for built-in preset voice Tina
    upd_tina = server.build_qwen_session_update(
        direction="zh-en", voice_mode="tina", phrases={"称义": "justification"}
    )
    assert upd_tina["session"]["voice"] == "Tina"
    assert upd_tina["session"]["audio"]["output"]["voice"] == "Tina"

    # session.update payload for custom pre-enrolled voice ID
    upd_custom = server.build_qwen_session_update(
        direction="zh-en", voice_mode="custom", custom_voice_id="qwen-vc-male-01"
    )
    assert upd_custom["session"]["voice"] == "qwen-vc-male-01"
    assert upd_custom["session"]["enable_voice_clone"] is True
    assert upd_custom["session"]["voice_clone_options"] == {"frequency": "never"}

    # session.update payload for real-time voice clone (once) + en-zh + speaker_fast
    upd_clone = server.build_qwen_session_update(
        direction="en-zh",
        voice_mode="clone_once",
        phrases={"justification": "称义"},
        vad_mode="speaker_fast",
    )
    assert upd_clone["session"]["voice"] == "default"
    assert upd_clone["session"]["enable_voice_clone"] is True
    assert upd_clone["session"]["voice_clone_options"] == {"frequency": "once"}
    assert upd_clone["session"]["translation"]["language"] == "zh"
    assert upd_clone["session"]["audio"]["input"]["turn_detection"]["type"] == "speaker_detection"
    assert upd_clone["session"]["audio"]["input"]["turn_detection"]["interrupt_response"] is False


def test_build_system_instruction_and_live_config_bidirectional():
    si_zh_en = server.build_system_instruction(
        "gemini-3.5-live-translate-preview",
        sermon_context="Passage: Romans 8",
        direction="zh-en",
    )
    assert "American English" in si_zh_en
    assert "Passage: Romans 8" in si_zh_en

    cfg_zh_en = server.build_live_config(
        model_id="gemini-3.5-live-translate-preview",
        system_instruction=si_zh_en,
        direction="zh-en",
    )
    assert cfg_zh_en.translation_config.target_language_code == "en"

    si_en_zh = server.build_system_instruction(
        "gemini-3.5-live-translate-preview",
        direction="en-zh",
    )
    cfg_en_zh = server.build_live_config(
        model_id="gemini-3.5-live-translate-preview",
        system_instruction=si_en_zh,
        direction="en-zh",
    )
    assert cfg_en_zh.translation_config.target_language_code == "zh-Hans"


def test_session_metrics_cost_estimation_qwen_and_gemini():
    # Qwen3.8 Beijing: 60s input (750 tok * ¥40/1M = ¥0.03) + 60s output (750 tok * ¥160/1M = ¥0.12) + 150 text tok * ¥100/1M = ¥0.015 => ¥0.165
    m_qwen = server.SessionMetrics(
        model="qwen3.8-livetranslate-flash-realtime",
        region="cn-beijing",
        input_audio_bytes=16000 * 2 * 60,
        output_audio_bytes=24000 * 2 * 60,
    )
    est_q = m_qwen.estimate_cost()
    assert est_q["currency"] == "CNY"
    assert est_q["currency_symbol"] == "¥"
    assert abs(est_q["estimated_cost"] - 0.165) < 0.0005

    # Gemini 3.5 Live Translate: 60s input + 60s output => $0.03675
    m_gem = server.SessionMetrics(
        model="gemini-3.5-live-translate-preview",
        input_audio_bytes=16000 * 2 * 60,
        output_audio_bytes=24000 * 2 * 60,
    )
    est_g = m_gem.estimate_cost()
    assert est_g["currency"] == "USD"
    assert abs(est_g["estimated_usd"] - 0.03675) < 0.0001


def test_qwen_webrtc_url_and_sdp_validation(monkeypatch):
    import pytest

    assert (
        server.build_qwen_webrtc_url("cn-beijing", "llm-abc123")
        == "https://llm-abc123.cn-beijing.maas.aliyuncs.com/api/v1/webrtc/realtime?model=qwen3.8-livetranslate-flash-realtime"
    )
    assert (
        server.build_qwen_webrtc_url("ap-southeast-1", "llm-sg999")
        == "https://llm-sg999.ap-southeast-1.maas.aliyuncs.com/api/v1/webrtc/realtime?model=qwen3.8-livetranslate-flash-realtime"
    )
    with pytest.raises(ValueError, match="Workspace ID"):
        server.build_qwen_webrtc_url("cn-beijing", "")

    monkeypatch.delenv("DASHSCOPE_WORKSPACE_ID", raising=False)
    client = TestClient(server.app)
    res = client.post(
        "/api/qwen/webrtc-sdp",
        json={
            "sdp": "v=0\r\n",
            "dashscope_api_key": "sk-test",
            "dashscope_region": "cn-beijing",
            "dashscope_workspace_id": "",
        },
    )
    assert res.status_code == 400
    assert "Workspace ID" in res.json()["error"]


def test_find_sentence_split_index_for_gemini():
    # Too short -> should NOT split yet
    assert server.find_sentence_split_index("Amen.", "zh-en") is None
    assert server.find_sentence_split_index("Peace to you.", "zh-en") is None

    # Abbreviations & numbers should NOT trigger premature splits
    abbr = "Today we are reading from Rom. 8 and listening to Dr. Lin speak about grace"
    assert server.find_sentence_split_index(abbr, "zh-en") is None

    # Normal completed English sentence (>= 45 chars) -> splits cleanly after period
    en_text = "Brothers and sisters, peace to you in the name of the Lord. Let us open Romans 8."
    idx = server.find_sentence_split_index(en_text, "zh-en")
    assert idx is not None
    assert en_text[:idx] == "Brothers and sisters, peace to you in the name of the Lord."
    assert en_text[idx:].lstrip() == "Let us open Romans 8."

    # Chinese target (en-zh) splits cleanly after Chinese period once >= 16 chars
    zh_text = "弟兄姊妹们平安，今天我们一起来读罗马书第八章。接下来我们看第一节。"
    idx_zh = server.find_sentence_split_index(zh_text, "en-zh")
    assert idx_zh is not None
    assert zh_text[:idx_zh] == "弟兄姊妹们平安，今天我们一起来读罗马书第八章。"
    assert zh_text[idx_zh:] == "接下来我们看第一节。"

    # Long run-on without period splits at comma once >= 160 chars
    long_runon = (
        "Because we have been justified through faith in Jesus Christ our Lord and Savior "
        "who gave himself for us on the cross, we now have peace with God and rejoice in the hope of his glory"
    )
    idx_comma = server.find_sentence_split_index(long_runon, "zh-en")
    assert idx_comma is not None
    assert long_runon[:idx_comma].endswith(",")


def test_api_keys_save_and_clear(tmp_path, monkeypatch):
    fake_env = tmp_path / ".env"
    fake_env.write_text("DASHSCOPE_API_KEY=sk-existing\nHOST=127.0.0.1\n", encoding="utf-8")
    monkeypatch.setattr(server, "ENV_FILE", fake_env)
    monkeypatch.setenv("DASHSCOPE_API_KEY", "sk-existing")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    client = TestClient(server.app)

    # Save GEMINI_API_KEY without touching DASHSCOPE_API_KEY
    r_save = client.post(
        "/api/keys",
        json={"provider": "gemini", "action": "save", "api_key": "AIza-test-key"},
    )
    assert r_save.status_code == 200
    assert r_save.json()["has_env_gemini_key"] is True
    assert r_save.json()["has_env_dashscope_key"] is True
    content = fake_env.read_text(encoding="utf-8")
    assert "GEMINI_API_KEY=AIza-test-key" in content
    assert "DASHSCOPE_API_KEY=sk-existing" in content

    # Clear GEMINI_API_KEY only
    r_clear = client.post(
        "/api/keys",
        json={"provider": "gemini", "action": "clear"},
    )
    assert r_clear.status_code == 200
    assert r_clear.json()["has_env_gemini_key"] is False
    assert r_clear.json()["has_env_dashscope_key"] is True
    content2 = fake_env.read_text(encoding="utf-8")
    assert "GEMINI_API_KEY=\n" in content2
    assert "DASHSCOPE_API_KEY=sk-existing" in content2


def test_websocket_missing_keys_return_clear_errors(monkeypatch):
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    client = TestClient(server.app)

    with client.websocket_connect("/ws/translate") as ws:
        initial = ws.receive_json()
        assert initial["type"] == "listener_count"

        ws.send_json(
            {
                "type": "start",
                "model": "qwen3.8-livetranslate-flash-realtime",
                "direction": "zh-en",
            }
        )
        msg = ws.receive_json()
        assert msg["type"] == "error"
        assert msg["fatal"] is True
        assert "DASHSCOPE_API_KEY" in msg["message"]

        ws.send_json(
            {
                "type": "start",
                "model": "gemini-3.5-live-translate-preview",
                "direction": "en-zh",
            }
        )
        msg2 = ws.receive_json()
        assert msg2["type"] == "error"
        assert msg2["fatal"] is True
        assert "GEMINI_API_KEY" in msg2["message"]


def test_mode2_listener_page_qrcode_and_tunnel_admin_protection():
    client = TestClient(server.app)

    # /listen and its static assets load cleanly
    r_listen = client.get("/listen")
    assert r_listen.status_code == 200
    assert "实时同声传译" in r_listen.text
    for asset in ("/static/listen.css", "/static/listen.js"):
        r_asset = client.get(asset)
        assert r_asset.status_code == 200

    # Offline SVG QR code generator
    r_qr = client.get("/api/qrcode", params={"url": "http://192.168.1.50:8765/listen"})
    assert r_qr.status_code == 200
    assert "image/svg+xml" in r_qr.headers["content-type"]
    assert "<svg" in r_qr.text

    # Requests arriving through Cloudflare Tunnel / reverse proxy must NEVER reach admin routes
    tunnel_headers = {"CF-Connecting-IP": "203.0.113.10", "X-Forwarded-For": "203.0.113.10"}

    r_root = client.get("/", headers=tunnel_headers, follow_redirects=False)
    assert r_root.status_code == 302
    assert r_root.headers["location"] == "/listen"

    assert client.get("/api/config", headers=tunnel_headers).status_code == 403
    assert (
        client.post(
            "/api/keys",
            headers=tunnel_headers,
            json={"provider": "gemini", "action": "clear"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/broadcast/settings",
            headers=tunnel_headers,
            json={"room_pin": "9999"},
        ).status_code
        == 403
    )
    assert client.post("/api/broadcast/tunnel/start", headers=tunnel_headers).status_code == 403
    assert client.post("/api/broadcast/tunnel/stop", headers=tunnel_headers).status_code == 403

    # Public broadcast status omits admin-only fields for proxied requests
    r_pub_status = client.get("/api/broadcast/status", headers=tunnel_headers)
    assert r_pub_status.status_code == 200
    pub_data = r_pub_status.json()
    assert "live" in pub_data
    assert "listener_count" in pub_data
    assert "room_pin" not in pub_data
    assert "lan_ip" not in pub_data


def test_mode2_1_to_n_fanout_ulaw_audio_late_join_and_pin(tmp_path, monkeypatch):
    import struct

    fake_env = tmp_path / ".env"
    fake_env.write_text("HOST=0.0.0.0\n", encoding="utf-8")
    monkeypatch.setattr(server, "ENV_FILE", fake_env)

    # Reset hub state cleanly for test isolation
    server.broadcast_hub.room_pin = ""
    server.broadcast_hub.public_url = ""
    client = TestClient(server.app)

    # 1. Soundbooth connects WebRTC broadcast uplink + starts session
    with client.websocket_connect("/ws/broadcast") as sb_ws:
        assert sb_ws.receive_json()["type"] == "listener_count"
        sb_ws.send_json(
            {
                "type": "broadcast_start",
                "model": "qwen3.8-livetranslate-flash-realtime",
                "direction": "zh-en",
                "transport": "webrtc",
            }
        )

        # 2. Two congregation phones connect simultaneously
        with client.websocket_connect("/ws/listen") as phone1, client.websocket_connect(
            "/ws/listen"
        ) as phone2:
            w1 = phone1.receive_json()
            w2 = phone2.receive_json()
            assert w1["type"] == "welcome"
            assert w1["live"] is True
            assert w2["type"] == "welcome"
            assert w2["listener_count"] == 2

            # Soundbooth receives live listener count updates (1 then 2)
            counts = []
            while len(counts) < 2:
                ev = sb_ws.receive_json()
                if ev["type"] == "listener_count":
                    counts.append(ev["count"])
            assert counts[-1] == 2

            # 3. Soundbooth broadcasts a translated caption + 24kHz PCM audio chunk (turn 7)
            sb_ws.send_json(
                {
                    "type": "output_transcript_replace",
                    "turn_id": 7,
                    "text": "Grace and peace to you in Christ.",
                    "stash": "",
                }
            )
            pcm_samples = b"\x00\x10\x00\xf0" * 100  # 400 bytes -> 200 samples -> 200 ulaw bytes
            sb_ws.send_bytes(struct.pack("<IH", 7, 24000) + pcm_samples)

            # Helper to drain listener_count notifications until target event
            def next_non_count_json(ws):
                for _ in range(5):
                    m = ws.receive_json()
                    if m.get("type") != "listener_count":
                        return m
                raise AssertionError("Expected non-count JSON message")

            c1 = next_non_count_json(phone1)
            c2 = next_non_count_json(phone2)
            assert c1["type"] == "output_transcript_replace"
            assert c1["text"] == "Grace and peace to you in Christ."
            assert c2["text"] == "Grace and peace to you in Christ."

            b1 = phone1.receive_bytes()
            b2 = phone2.receive_bytes()
            assert b1 == b2
            codec, turn_id, sr = struct.unpack("<BIH", b1[:7])
            assert codec == 3  # Lossless Int16 PCM with explicit sampleRate for <= 25 listeners
            assert turn_id == 7
            assert sr == 24000
            assert b1[7:] == pcm_samples

            # Also verify adaptive μ-law codec (codec=4) activates when > PCM_LOSSLESS_MAX_LISTENERS
            orig_limit = server.broadcast_hub.PCM_LOSSLESS_MAX_LISTENERS
            try:
                server.broadcast_hub.PCM_LOSSLESS_MAX_LISTENERS = 1
                sb_ws.send_bytes(struct.pack("<IH", 8, 48000) + pcm_samples)
                b1_ulaw = phone1.receive_bytes()
                b2_ulaw = phone2.receive_bytes()
                assert b1_ulaw == b2_ulaw
                codec_u, turn_u, sr_u = struct.unpack("<BIH", b1_ulaw[:7])
                assert codec_u == 4  # G.711 μ-law with explicit sampleRate
                assert turn_u == 8
                assert sr_u == 48000
                assert len(b1_ulaw) == 7 + len(pcm_samples) // 2
            finally:
                server.broadcast_hub.PCM_LOSSLESS_MAX_LISTENERS = orig_limit

            # 4. A 3rd late-joining phone immediately receives recent caption history
            with client.websocket_connect("/ws/listen") as phone3:
                w3 = phone3.receive_json()
                assert w3["type"] == "welcome"
                assert any(
                    item["turn_id"] == 7 and "Grace and peace" in item["target_text"]
                    for item in w3["history"]
                )

    # 5. Optional Room PIN gate & public URL normalization
    r_pin = client.post(
        "/api/broadcast/settings",
        json={"room_pin": "2026", "public_url": "sermon.example.com"},
    )
    assert r_pin.status_code == 200
    snap = r_pin.json()
    assert snap["requires_pin"] is True
    assert snap["effective_listen_url"] == "https://sermon.example.com/listen"

    with client.websocket_connect("/ws/listen") as bad_phone:
        auth_msg = bad_phone.receive_json()
        assert auth_msg["type"] == "auth_required"

    with client.websocket_connect("/ws/listen?pin=2026") as ok_phone:
        ok_welcome = ok_phone.receive_json()
        assert ok_welcome["type"] == "welcome"

    # Reset PIN & public_url cleanly
    r_reset = client.post("/api/broadcast/settings", json={"room_pin": "", "public_url": ""})
    assert r_reset.status_code == 200
    assert r_reset.json()["requires_pin"] is False


def test_cloudflared_tunnel_manager_start_and_stop(tmp_path, monkeypatch):
    fake_bin = tmp_path / "cloudflared"
    fake_bin.write_text(
        "#!/usr/bin/env bash\n"
        "echo 'INF |  https://grace-church-test.trycloudflare.com  |' >&2\n"
        "sleep 30\n",
        encoding="utf-8",
    )
    fake_bin.chmod(0o755)
    monkeypatch.setattr(server.tunnel_manager, "find_binary", lambda: str(fake_bin))

    client = TestClient(server.app)
    r_start = client.post("/api/broadcast/tunnel/start")
    assert r_start.status_code == 200
    data = r_start.json()
    assert data["tunnel_running"] is True
    assert data["tunnel_url"] == "https://grace-church-test.trycloudflare.com"
    assert data["effective_listen_url"] == "https://grace-church-test.trycloudflare.com/listen"

    r_stop = client.post("/api/broadcast/tunnel/stop")
    assert r_stop.status_code == 200
    stopped = r_stop.json()
    assert stopped["tunnel_running"] is False
    assert stopped["tunnel_url"] == ""


def test_tunnel_429_fast_fails_and_falls_back_to_localhost_run(tmp_path, monkeypatch):
    # Simulate Cloudflare Quick Tunnel immediately failing with HTTP 429
    fake_cf = tmp_path / "cloudflared"
    fake_cf.write_text(
        "#!/usr/bin/env bash\n"
        "echo 'quick tunnel provisioning failed with status 429: [10000] Tunnelstore request failed' >&2\n"
        "exit 1\n",
        encoding="utf-8",
    )
    fake_cf.chmod(0o755)

    # Simulate localhost.run SSH fallback succeeding immediately
    fake_ssh = tmp_path / "ssh"
    fake_ssh.write_text(
        "#!/usr/bin/env bash\n"
        "echo 'abc123.app.lhr.life tunneled with tls termination, https://abc123.app.lhr.life'\n"
        "sleep 30\n",
        encoding="utf-8",
    )
    fake_ssh.chmod(0o755)

    monkeypatch.setattr(server.tunnel_manager, "find_binary", lambda: str(fake_cf))
    monkeypatch.setattr(server.tunnel_manager, "find_ssh_binary", lambda: str(fake_ssh))
    monkeypatch.delenv("CLOUDFLARE_TUNNEL_TOKEN", raising=False)

    client = TestClient(server.app)
    r_start = client.post("/api/broadcast/tunnel/start")
    assert r_start.status_code == 200
    data = r_start.json()
    assert data["tunnel_running"] is True
    assert data["tunnel_url"] == "https://abc123.app.lhr.life"
    assert data["effective_listen_url"] == "https://abc123.app.lhr.life/listen"

    r_stop = client.post("/api/broadcast/tunnel/stop")
    assert r_stop.status_code == 200
    assert r_stop.json()["tunnel_running"] is False


def test_mode3_mobile_host_pwa_and_cloud_host_pin_auth(monkeypatch):
    monkeypatch.setenv("HOST_PIN", "church8899")
    server.broadcast_hub.public_url = ""
    client = TestClient(server.app, base_url="https://testserver")

    # 1. /host page and PWA assets load cleanly
    assert client.get("/host").status_code == 200
    assert client.get("/sw.js").status_code == 200
    for asset in (
        "/static/host.css",
        "/static/host.js",
        "/static/manifest.json",
        "/static/host-manifest.json",
        "/static/icon-192.png",
        "/static/icon-512.png",
    ):
        assert client.get(asset).status_code == 200

    # 2. Simulate cloud reverse-proxy visitor (Render/Fly.io headers)
    cloud_headers = {
        "X-Forwarded-For": "198.51.100.22",
        "X-Forwarded-Proto": "https",
        "X-Forwarded-Host": "cccl-live.onrender.com",
    }

    # Unauthenticated cloud visitor cannot access /api/config
    assert client.get("/api/host/status", headers=cloud_headers).json()["authorized"] is False
    assert client.get("/api/config", headers=cloud_headers).status_code == 403

    # Wrong HOST_PIN -> 401
    r_bad = client.post("/api/host/login", headers=cloud_headers, json={"pin": "wrong"})
    assert r_bad.status_code == 401

    # Correct HOST_PIN -> sets HttpOnly session cookie, grants /api/config and infers cloud /listen URL
    r_ok = client.post("/api/host/login", headers=cloud_headers, json={"pin": "church8899"})
    assert r_ok.status_code == 200
    assert r_ok.json()["authorized"] is True
    assert client.get("/api/config", headers=cloud_headers).status_code == 200

    status = client.get("/api/broadcast/status", headers=cloud_headers).json()
    assert status["effective_listen_url"] == "https://cccl-live.onrender.com/listen"

    # Even authenticated cloud host CANNOT overwrite cloud env keys via /api/keys or start local tunnel
    assert (
        client.post(
            "/api/keys",
            headers=cloud_headers,
            json={"provider": "gemini", "action": "clear"},
        ).status_code
        == 403
    )
    assert client.post("/api/broadcast/tunnel/start", headers=cloud_headers).status_code == 403

    # Logout clears session cookie
    assert client.post("/api/host/logout", headers=cloud_headers).status_code == 200
    assert client.get("/api/config", headers=cloud_headers).status_code == 403


def test_bible_reference_parsing_chinese_and_english():
    import bible_scripture

    assert bible_scripture.parse_zh_number("一") == 1
    assert bible_scripture.parse_zh_number("八") == 8
    assert bible_scripture.parse_zh_number("十") == 10
    assert bible_scripture.parse_zh_number("十三") == 13
    assert bible_scripture.parse_zh_number("二十八") == 28
    assert bible_scripture.parse_zh_number("一百一十九") == 119
    assert bible_scripture.parse_zh_number("一零五") == 105
    assert bible_scripture.parse_zh_number("16") == 16

    refs_zh = bible_scripture.extract_bible_references(
        "弟兄姊妹请翻开罗马书第八章第一节，再看诗篇第二十三篇第一到三节。"
    )
    assert [r.canonical for r in refs_zh] == ["Romans 8:1", "Psalms 23:1-3"]

    refs_mixed = bible_scripture.extract_bible_references(
        "我们读约翰福音3章16节，还有哥林多前书13:4-7"
    )
    assert [r.canonical for r in refs_mixed] == ["John 3:16", "1 Corinthians 13:4-7"]

    refs_en = bible_scripture.extract_bible_references(
        "Let us turn to Romans 8:1-2 and 1 John 4:8."
    )
    assert [r.canonical for r in refs_en] == ["Romans 8:1-2", "1 John 4:8"]


def test_scripture_preload_index_and_prompt_injection():
    import bible_scripture

    sample_esv = (
        "Romans 8\n"
        "[1] There is therefore now no condemnation for those who are in Christ Jesus.\n"
        "[2] For the law of the Spirit of life has set you free in Christ Jesus from the law of sin and death.\n"
        "John 3:16 For God so loved the world, that he gave his only Son.\n"
    )
    resolver = bible_scripture.ScriptureResolver()
    count = resolver.configure(version="ESV", passage_text=sample_esv)
    assert count == 3

    ref = bible_scripture.extract_bible_references("罗马书第八章第一到二节")[0]
    card = resolver.lookup_preloaded(ref)
    assert card is not None
    assert card["reference"] == "Romans 8:1-2"
    assert card["version"] == "ESV"
    assert card["source"] == "preloaded"
    assert "no condemnation" in card["text"]
    assert "law of the Spirit of life" in card["text"]

    si = server.build_system_instruction(
        "gemini-3.5-live-translate-preview",
        sermon_context="Sermon: Life in the Spirit",
        direction="zh-en",
        bible_version="ESV",
        scripture_passage=sample_esv,
    )
    assert "English Standard Version (ESV)" in si
    assert "Reference wording for today's Bible passages (ESV)" in si
    assert "no condemnation for those who are in Christ Jesus" in si
    # Must NOT contain conflicting "DO NOT translate" directive that triggers Live Translate loops
    assert "DO NOT translate" not in si

    # Repetition-loop detector must catch real 3x loops and ignore normal speech
    assert server.detect_repetition_loop(
        "Romans chapter 8, verses 1-3. Romans chapter 8, verses 1-3. Romans chapter 8, verses 1-3."
    ) is True
    assert server.detect_repetition_loop(
        "so I also know that the greatest value of a person lies in loving the Lord, "
        "so I also know that the greatest value of a person lies in loving the Lord, "
        "so I also know that the greatest value of a person lies in loving the Lord,"
    ) is True
    assert server.detect_repetition_loop(
        "Brothers and sisters, peace to you. Today we open Romans 8. Amen, Amen!"
    ) is False

    client = TestClient(server.app)
    cfg = client.get("/api/config").json()
    assert cfg["default_bible_version"] == "ESV"
    assert any(v["id"] == "ESV" for v in cfg["bible_versions"])
    assert any(v["id"] == "NIV" for v in cfg["bible_versions"])


def test_live_scripture_card_broadcast_late_join_and_clear():
    server.broadcast_hub.room_pin = ""
    server.broadcast_hub.public_url = ""
    client = TestClient(server.app)

    preloaded = (
        "Romans 8:1 There is therefore now no condemnation for those who are in Christ Jesus.\n"
        "Romans 8:2 For the law of the Spirit of life has set you free in Christ Jesus."
    )

    with client.websocket_connect("/ws/broadcast") as sb_ws:
        assert sb_ws.receive_json()["type"] == "listener_count"
        sb_ws.send_json(
            {
                "type": "broadcast_start",
                "model": "qwen3.8-livetranslate-flash-realtime",
                "direction": "zh-en",
                "transport": "webrtc",
                "bible_version": "ESV",
                "scripture_passage": preloaded,
                "scripture_auto_detect": True,
            }
        )

        with client.websocket_connect("/ws/listen") as phone1:
            w1 = phone1.receive_json()
            assert w1["type"] == "welcome"
            assert w1["active_scripture"] is None

            # Pastor speaks a Chinese Bible reference -> triggers 0ms preloaded ESV card
            sb_ws.send_json(
                {
                    "type": "input_transcript_replace",
                    "turn_id": 11,
                    "text": "请弟兄姊妹翻开罗马书第八章第一节",
                    "stash": "",
                }
            )

            # Both soundbooth and listener receive scripture_card
            def wait_for_type(ws, target_type):
                for _ in range(8):
                    m = ws.receive_json()
                    if m.get("type") == target_type:
                        return m
                raise AssertionError(f"Did not receive {target_type}")

            sb_card = wait_for_type(sb_ws, "scripture_card")
            ph_card = wait_for_type(phone1, "scripture_card")
            assert sb_card["reference"] == "Romans 8:1"
            assert sb_card["version"] == "ESV"
            assert "no condemnation" in sb_card["text"]
            assert ph_card["reference"] == "Romans 8:1"
            assert ph_card["text"] == sb_card["text"]

            # Late-joining phone gets active_scripture immediately in welcome
            with client.websocket_connect("/ws/listen") as phone2:
                w2 = phone2.receive_json()
                assert w2["type"] == "welcome"
                assert w2["active_scripture"]["reference"] == "Romans 8:1"
                assert w2["active_scripture"]["version"] == "ESV"

            # Host clears active scripture card -> broadcasts scripture_clear
            r_clear = client.post("/api/scripture/clear")
            assert r_clear.status_code == 200
            assert wait_for_type(phone1, "scripture_clear")["type"] == "scripture_clear"
            assert wait_for_type(sb_ws, "scripture_clear")["type"] == "scripture_clear"

    # Proxied unauthenticated visitor cannot call scripture host endpoints
    tunnel_headers = {"CF-Connecting-IP": "203.0.113.10", "X-Forwarded-For": "203.0.113.10"}
    assert client.post("/api/scripture/clear", headers=tunnel_headers).status_code == 403
    assert (
        client.post(
            "/api/scripture/fetch",
            headers=tunnel_headers,
            json={"reference": "John 3:16", "version": "ESV"},
        ).status_code
        == 403
    )


def test_api_bible_usfm_classification_and_passage_fetch(monkeypatch):
    import asyncio
    import bible_scripture

    # Every canonical book must have a valid 3-letter USFM code
    for canonical, _ in bible_scripture._BOOK_ALIASES:
        assert canonical in bible_scripture.BOOK_TO_USFM

    ref1 = bible_scripture.extract_bible_references("约翰福音 3:16")[0]
    assert bible_scripture.to_usfm_passage_id(ref1) == "JHN.3.16"
    ref2 = bible_scripture.extract_bible_references("罗马书第八章第一到四节")[0]
    assert bible_scripture.to_usfm_passage_id(ref2) == "ROM.8.1-ROM.8.4"
    ref3 = bible_scripture.BibleReference(book="Psalms", chapter=23)
    assert bible_scripture.to_usfm_passage_id(ref3) == "PSA.23.1-PSA.23.3"

    # API.Bible catalog entry classification
    assert bible_scripture._classify_api_bible_version(
        {"id": "78a9f6124f344018-01", "abbreviation": "NIV11", "abbreviationLocal": "NIV", "name": "New International Version 2011"}
    )[0] == "NIV"
    assert bible_scripture._classify_api_bible_version(
        {"id": "nlt-id", "abbreviation": "NLT", "abbreviationLocal": "NLT", "name": "New Living Translation"}
    )[0] == "NLT"
    assert bible_scripture._classify_api_bible_version(
        {"id": "bba9f40183526463-01", "abbreviation": "BSB", "abbreviationLocal": "BSB", "name": "Berean Standard Bible"}
    )[0] == "BSB"

    # Plain-text numbered passage formatting round-trips through preload indexer
    card_txt, preload_txt = bible_scripture._format_numbered_passage(
        "  [1] Therefore, there is now no condemnation for those who are in Christ Jesus, "
        "[2] because through Christ Jesus the law of the Spirit who gives life has set you free.  ",
        ref2,
        "Romans 8:1-2",
    )
    assert "[1] Therefore" in card_txt and "[2] because through Christ Jesus" in card_txt
    indexed = bible_scripture.index_preloaded_scripture(preload_txt)
    assert indexed[("Romans", 8, 1)].startswith("Therefore, there is now no condemnation")
    assert indexed[("Romans", 8, 2)].startswith("because through Christ Jesus")

    # Mocked end-to-end API.Bible fetch via ScriptureResolver
    class FakeResp:
        def __init__(self, status_code, payload):
            self.status_code = status_code
            self._payload = payload

        def json(self):
            return self._payload

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, headers=None, params=None):
            assert headers and headers.get("api-key") == "test-api-bible-key"
            if url.endswith("/v1/bibles"):
                return FakeResp(
                    200,
                    {
                        "data": [
                            {
                                "id": "78a9f6124f344018-01",
                                "abbreviation": "NIV11",
                                "abbreviationLocal": "NIV",
                                "name": "New International Version 2011",
                            }
                        ]
                    },
                )
            assert "/passages/JHN.3.16" in url
            return FakeResp(
                200,
                {
                    "data": {
                        "reference": "John 3:16",
                        "content": "[16] For God so loved the world that he gave his one and only Son, that whoever believes in him shall not perish but have eternal life.",
                    }
                },
            )

    monkeypatch.setenv("API_BIBLE_KEY", "test-api-bible-key")
    monkeypatch.setattr(bible_scripture.httpx, "AsyncClient", FakeAsyncClient)

    resolver = bible_scripture.ScriptureResolver()
    res = asyncio.run(resolver.fetch_remote("约翰福音 3:16", "NIV"))
    assert res["source"] == "api_bible"
    assert res["version"] == "NIV"
    assert res["reference"] == "John 3:16"
    assert "one and only Son" in res["text"]
    assert "[John 3:16]" in res["preload_text"]


def test_batch_multi_book_scripture_fetch_and_deduplication(monkeypatch):
    import asyncio
    import bible_scripture

    # Mixed Chinese + English, multiple books, order preserved, duplicate ref deduped
    refs = bible_scripture.parse_batch_references(
        "约翰福音 3:16，Romans 8:1-2；诗篇 23:1-2，John 3:16"
    )
    assert [r.canonical for r in refs] == ["John 3:16", "Romans 8:1-2", "Psalms 23:1-2"]

    # Mock fetch_remote to verify multi-book fetch & overlapping verse line dedup
    resolver = bible_scripture.ScriptureResolver()

    async def fake_fetch(ref_str, version=None, direction=None):
        if "John 3:16" in ref_str:
            return {
                "reference": "John 3:16",
                "version": "NIV",
                "requested_version": "NIV",
                "text": "For God so loved the world...",
                "preload_text": "[John 3:16] For God so loved the world...",
                "source": "api_bible",
            }
        if "Romans 8:1-2" in ref_str:
            return {
                "reference": "Romans 8:1-2",
                "version": "NIV",
                "requested_version": "NIV",
                "text": "[1] No condemnation [2] Law of the Spirit",
                "preload_text": "[Romans 8:1] No condemnation\n[Romans 8:2] Law of the Spirit",
                "source": "api_bible",
            }
        return {
            "reference": "Romans 8:2-3",
            "version": "NIV",
            "requested_version": "NIV",
            "text": "[2] Law of the Spirit [3] For what the law was powerless",
            "preload_text": "[Romans 8:2] Law of the Spirit\n[Romans 8:3] For what the law was powerless",
            "source": "api_bible",
        }

    monkeypatch.setattr(resolver, "fetch_remote", fake_fetch)

    batch = asyncio.run(
        resolver.fetch_many_remote("约翰福音 3:16，罗马书 8:1-2；Romans 8:2-3", "NIV")
    )
    assert batch["count"] == 3
    assert batch["references"] == ["John 3:16", "Romans 8:1-2", "Romans 8:2-3"]
    # Overlapping [Romans 8:2] must appear only ONCE
    lines = batch["preload_text"].splitlines()
    assert len(lines) == 4
    assert lines[0].startswith("[John 3:16]")
    assert lines[1].startswith("[Romans 8:1]")
    assert lines[2].startswith("[Romans 8:2]")
    assert lines[3].startswith("[Romans 8:3]")


def test_qwen_scripture_cuv_phrase_injection(monkeypatch):
    import asyncio
    import bible_scripture

    assert bible_scripture.BOOK_TO_NUMBER["Genesis"] == 1
    assert bible_scripture.BOOK_TO_NUMBER["John"] == 43
    assert bible_scripture.BOOK_TO_NUMBER["Romans"] == 45
    assert bible_scripture.BOOK_TO_NUMBER["Revelation"] == 66

    resolver = bible_scripture.ScriptureResolver()

    async def fake_cuv_chapter(book, ch):
        if (book, ch) == ("John", 3):
            return {16: "神爱世人，甚至将他的独生子赐给他们，叫一切信他的，不至灭亡，反得永生。"}
        if (book, ch) == ("Romans", 8):
            return {1: "如今，那些在基督耶稣里的就不定罪了。"}
        return {}

    monkeypatch.setattr(resolver, "fetch_cuv_chapter", fake_cuv_chapter)

    preloaded = (
        "[John 3:16] For God so loved the world that he gave his one and only Son, that whoever believes in him shall not perish but have eternal life.\n"
        "[Romans 8:1] Therefore, there is now no condemnation for those who are in Christ Jesus,"
    )

    zh_en = asyncio.run(resolver.build_qwen_scripture_phrases(preloaded, direction="zh-en"))
    assert len(zh_en) == 2
    assert (
        zh_en["神爱世人，甚至将他的独生子赐给他们，叫一切信他的，不至灭亡，反得永生。"]
        == "For God so loved the world that he gave his one and only Son, that whoever believes in him shall not perish but have eternal life."
    )
    assert (
        zh_en["如今，那些在基督耶稣里的就不定罪了。"]
        == "Therefore, there is now no condemnation for those who are in Christ Jesus,"
    )

    en_zh = asyncio.run(resolver.build_qwen_scripture_phrases(preloaded, direction="en-zh"))
    assert len(en_zh) == 2
    assert (
        en_zh["Therefore, there is now no condemnation for those who are in Christ Jesus,"]
        == "如今，那些在基督耶稣里的就不定罪了。"
    )


def test_en_zh_spoken_english_refs_and_chinese_cuv_scripture_card(monkeypatch):
    import bible_scripture

    # Spoken English number words and "Book ch verse v" (without "chapter") must all parse
    refs = bible_scripture.extract_bible_references(
        "Let us read John chapter three, verse sixteen, Romans 8, verse 1, "
        "and Psalm twenty-three verses one through three.",
        require_verse=True,
    )
    assert [r.canonical for r in refs] == ["John 3:16", "Romans 8:1", "Psalms 23:1-3"]
    assert [r.zh_canonical for r in refs] == ["约翰福音 3:16", "罗马书 8:1", "诗篇 23:1-3"]

    # Preloaded Chinese 和合本 indexing + en-zh live broadcast card
    async def fake_cuv_chapter(book, ch):
        if (book, ch) == ("John", 3):
            return {16: "神爱世人，甚至将他的独生子赐给他们，叫一切信他的，不至灭亡，反得永生。"}
        return {}

    monkeypatch.setattr(server.broadcast_hub.scripture_resolver, "fetch_cuv_chapter", fake_cuv_chapter)
    server.broadcast_hub.scripture_resolver._cache.clear()
    server.broadcast_hub.room_pin = ""
    server.broadcast_hub.public_url = ""

    client = TestClient(server.app)

    # 1. Preload fetch endpoint with direction="en-zh" returns Chinese 和合本
    r_fetch = client.post(
        "/api/scripture/fetch",
        json={"reference": "John 3:16", "version": "NIV", "direction": "en-zh"},
    )
    assert r_fetch.status_code == 200
    fdata = r_fetch.json()
    assert fdata["version"] == "和合本"
    assert fdata["reference"] == "约翰福音 3:16"
    assert "神爱世人" in fdata["text"]
    assert "[约翰福音 3:16]" in fdata["preload_text"]

    # 2. Live en-zh broadcast: English speaker says "John 3 verse 16" -> emits Chinese 和合本 card!
    with client.websocket_connect("/ws/broadcast") as sb_ws:
        assert sb_ws.receive_json()["type"] == "listener_count"
        sb_ws.send_json(
            {
                "type": "broadcast_start",
                "model": "qwen3.8-livetranslate-flash-realtime",
                "direction": "en-zh",
                "transport": "webrtc",
                "bible_version": "NIV",
                "scripture_passage": "",
                "scripture_auto_detect": True,
            }
        )

        with client.websocket_connect("/ws/listen") as phone:
            w = phone.receive_json()
            assert w["type"] == "welcome"
            assert w["direction"] == "en-zh"

            sb_ws.send_json(
                {
                    "type": "input_transcript_replace",
                    "turn_id": 1,
                    "text": "Today let's read John 3, verse 16 together.",
                    "stash": "",
                }
            )

            def wait_for_type(ws, target_type):
                for _ in range(8):
                    m = ws.receive_json()
                    if m.get("type") == target_type:
                        return m
                raise AssertionError(f"Did not receive {target_type}")

            sb_card = wait_for_type(sb_ws, "scripture_card")
            ph_card = wait_for_type(phone, "scripture_card")
            assert sb_card["reference"] == "约翰福音 3:16"
            assert sb_card["version"] == "和合本"
            assert "神爱世人" in sb_card["text"]
            assert ph_card["reference"] == "约翰福音 3:16"
            assert ph_card["version"] == "和合本"
            assert ph_card["text"] == sb_card["text"]


def test_qwen_cross_turn_and_punctuated_scripture_detection(monkeypatch):
    import bible_scripture

    # Exact punctuation patterns seen in Qwen3.8 logs
    assert [
        r.canonical
        for r in bible_scripture.extract_bible_references("罗马书第八章，第一节到第二节。", require_verse=True)
    ] == ["Romans 8:1-2"]
    assert [
        r.canonical
        for r in bible_scripture.extract_bible_references("罗马书 第八章。 第一节、第二节、第三节。", require_verse=True)
    ] == ["Romans 8:1-3"]
    assert [
        r.canonical
        for r in bible_scripture.extract_bible_references("Romans chapter eight. verses one, two, three.", require_verse=True)
    ] == ["Romans 8:1-3"]

    # End-to-end cross-turn detection on BroadcastHub (Qwen WebRTC fast-VAD split!)
    preloaded_gen = (
        "[Genesis 1:1] In the beginning God created the heavens and the earth.\n"
        "[Genesis 1:2] Now the earth was formless and empty."
    )
    server.broadcast_hub.room_pin = ""
    server.broadcast_hub.public_url = ""
    client = TestClient(server.app)

    def wait_for_type(ws, target_type):
        for _ in range(10):
            m = ws.receive_json()
            if m.get("type") == target_type:
                return m
        raise AssertionError(f"Did not receive {target_type}")

    # 1. Qwen zh-en splits "创世纪" (turn 2) and "一章一到二节" (turn 3)
    with client.websocket_connect("/ws/broadcast") as sb_ws:
        assert sb_ws.receive_json()["type"] == "listener_count"
        sb_ws.send_json(
            {
                "type": "broadcast_start",
                "model": "qwen3.8-livetranslate-flash-realtime",
                "direction": "zh-en",
                "transport": "webrtc",
                "bible_version": "NIV",
                "scripture_passage": preloaded_gen,
                "scripture_auto_detect": True,
            }
        )
        sb_ws.send_json({"type": "input_transcript_replace", "turn_id": 2, "text": "创世纪", "stash": ""})
        sb_ws.send_json({"type": "input_transcript_replace", "turn_id": 3, "text": "一章一到二节", "stash": ""})
        card_zh_en = wait_for_type(sb_ws, "scripture_card")
        assert card_zh_en["reference"] == "Genesis 1:1-2"
        assert "In the beginning God created" in card_zh_en["text"]

    # 2. Qwen en-zh splits "Romans" (turn 2), "chapter eight." (turn 3), "verses one, two, three." (turn 4)
    async def fake_cuv_chapter(book, ch):
        if (book, ch) == ("Romans", 8):
            return {
                1: "如今，那些在基督耶稣里的就不定罪了。",
                2: "因为赐生命圣灵的律，在基督耶稣里释放了我，使我脱离罪和死的律了。",
                3: "律法既因肉体软弱，有所不能行的，神就差遣自己的儿子，成为罪身的形状，作了赎罪祭，在肉体中定了罪案，",
            }
        return {}

    monkeypatch.setattr(server.broadcast_hub.scripture_resolver, "fetch_cuv_chapter", fake_cuv_chapter)
    server.broadcast_hub.scripture_resolver._cache.clear()

    with client.websocket_connect("/ws/broadcast") as sb_ws:
        assert sb_ws.receive_json()["type"] == "listener_count"
        sb_ws.send_json(
            {
                "type": "broadcast_start",
                "model": "qwen3.8-livetranslate-flash-realtime",
                "direction": "en-zh",
                "transport": "webrtc",
                "bible_version": "NIV",
                "scripture_passage": "",
                "scripture_auto_detect": True,
            }
        )
        sb_ws.send_json({"type": "input_transcript_replace", "turn_id": 2, "text": "Romans", "stash": ""})
        sb_ws.send_json({"type": "input_transcript_replace", "turn_id": 3, "text": "chapter eight.", "stash": ""})
        sb_ws.send_json({"type": "input_transcript_replace", "turn_id": 4, "text": "verses one, two, three.", "stash": ""})
        card_en_zh = wait_for_type(sb_ws, "scripture_card")
        assert card_en_zh["reference"] == "罗马书 8:1-3"
        assert card_en_zh["version"] == "和合本"
        assert "不定罪了" in card_en_zh["text"]

        # 3. Chapter-only mention like "Genesis chapter 1" / "创世记第一章" also triggers verses 1-3!
        async def fake_cuv_gen(book, ch):
            if (book, ch) == ("Genesis", 1):
                return {1: "起初，神创造天地。", 2: "地是空虚混沌，渊面黑暗。", 3: "神说：要有光，就有了光。"}
            return {}

        monkeypatch.setattr(server.broadcast_hub.scripture_resolver, "fetch_cuv_chapter", fake_cuv_gen)
        sb_ws.send_json({"type": "input_transcript_replace", "turn_id": 5, "text": "Genesis chapter 1", "stash": ""})
        card_ch = wait_for_type(sb_ws, "scripture_card")
        assert card_ch["reference"] == "创世记 1:1-3"
        assert card_ch["version"] == "和合本"
        assert "起初，神创造天地" in card_ch["text"]


def test_onboarding_wizard_keys_and_one_click_updater(tmp_path, monkeypatch):
    import io
    import os
    import zipfile

    fake_env = tmp_path / ".env"
    fake_env.write_text("HOST=0.0.0.0\n", encoding="utf-8")
    monkeypatch.setattr(server, "ENV_FILE", fake_env)
    monkeypatch.delenv("DASHSCOPE_WORKSPACE_ID", raising=False)

    client = TestClient(server.app)

    # 1. Homepage renders both First-Run Onboarding Card & 1-Click Update button
    res_home = client.get("/")
    assert res_home.status_code == 200
    assert 'id="onboardingCard"' in res_home.text
    assert 'id="updateAppBtn"' in res_home.text

    # 2. /api/keys supports saving & clearing workspace_id for onboarding wizard
    r_ws = client.post(
        "/api/keys",
        json={"provider": "workspace_id", "action": "save", "api_key": "llm-test-999"},
    )
    assert r_ws.status_code == 200
    assert r_ws.json()["has_env_workspace_id"] is True
    assert "DASHSCOPE_WORKSPACE_ID=llm-test-999" in fake_env.read_text(encoding="utf-8")

    # 3. _apply_zip_bytes_update overlays new files while strictly preserving .env, .venv, logs
    app_dir = tmp_path / "app"
    app_dir.mkdir()
    (app_dir / ".env").write_text("SECRET=keep-me\n", encoding="utf-8")
    (app_dir / "logs").mkdir()
    (app_dir / "logs" / "sermon.txt").write_text("keep-log\n", encoding="utf-8")
    (app_dir / "server.py").write_text("# old\n", encoding="utf-8")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("sermon-live-translator-main/server.py", "# new-version\n")
        zf.writestr("sermon-live-translator-main/start.sh", "#!/usr/bin/env bash\necho ok\n")
        zf.writestr("sermon-live-translator-main/.env", "SECRET=overwrite-attempt\n")
        zf.writestr("sermon-live-translator-main/logs/sermon.txt", "overwrite-log\n")
        zf.writestr("sermon-live-translator-main/static/new.js", "console.log(1);\n")

    copied = server._apply_zip_bytes_update(buf.getvalue(), app_dir)
    assert copied >= 3
    assert (app_dir / "server.py").read_text(encoding="utf-8") == "# new-version\n"
    assert (app_dir / "static" / "new.js").read_text(encoding="utf-8") == "console.log(1);\n"
    if os.name != "nt":
        assert os.access(app_dir / "start.sh", os.X_OK)
    assert (app_dir / ".env").read_text(encoding="utf-8") == "SECRET=keep-me\n"
    assert (app_dir / "logs" / "sermon.txt").read_text(encoding="utf-8") == "keep-log\n"

    # 4. System update endpoints enforce local-admin-only access
    r_ext = client.post(
        "/api/system/update",
        headers={"X-Forwarded-For": "203.0.113.5"},
    )
    assert r_ext.status_code == 403

    # 5. Refuse self-update while live translation is active (409)
    monkeypatch.setattr(server.broadcast_hub, "live", True)
    r_busy = client.post("/api/system/update")
    assert r_busy.status_code == 409
    monkeypatch.setattr(server.broadcast_hub, "live", False)

    # 6. Clean up_to_date & updated responses
    async def fake_update_noop(_dir):
        return {"method": "git", "changed": False, "deps_updated": False, "current_sha": "abc1234"}

    monkeypatch.setattr(server, "perform_self_update", fake_update_noop)
    r_noop = client.post("/api/system/update")
    assert r_noop.status_code == 200
    assert r_noop.json()["status"] == "up_to_date"

    async def fake_update_applied(_dir):
        return {"method": "zip", "changed": True, "deps_updated": False, "current_sha": None}

    monkeypatch.setattr(server, "perform_self_update", fake_update_applied)
    monkeypatch.delenv("SERMON_SUPERVISED", raising=False)
    r_done = client.post("/api/system/update")
    assert r_done.status_code == 200
    assert r_done.json()["status"] == "updated"


def test_mobile_host_scene_mode_sermon_vs_meeting():
    client = TestClient(server.app)

    # 1. /host page exposes Sermon vs Multi-Speaker Meeting switcher
    res_host = client.get("/host")
    assert res_host.status_code == 200
    assert 'id="sceneSermonBtn"' in res_host.text
    assert 'id="sceneMeetingBtn"' in res_host.text

    # 2. /api/config exposes meeting_rules for both directions
    cfg = client.get("/api/config").json()
    dirs = {d["id"]: d for d in cfg["directions"]}
    assert "multi-speaker group meeting" in dirs["zh-en"]["meeting_rules"]
    assert "multi-speaker group meeting" in dirs["en-zh"]["meeting_rules"]

    # 3. build_system_instruction omits Bible phrasing in meeting mode, keeps it in sermon mode
    si_meeting = server.build_system_instruction(
        "gemini-3.5-live-translate-preview",
        sermon_context="Q4 review; Alpha=Project Alpha",
        direction="zh-en",
        bible_version="NIV",
        scripture_passage="John 3:16 For God so loved the world",
        scene_mode="meeting",
    )
    assert "multi-speaker group meeting" in si_meeting
    assert "Today's meeting agenda" in si_meeting
    assert "New International Version" not in si_meeting
    assert "For God so loved the world" not in si_meeting

    si_sermon = server.build_system_instruction(
        "gemini-3.5-live-translate-preview",
        direction="zh-en",
        bible_version="NIV",
        scene_mode="sermon",
    )
    assert "New International Version" in si_sermon

    # 4. Qwen session update for meeting mode uses clone_always + speaker_detection
    upd = server.build_qwen_session_update(
        direction="zh-en",
        voice_mode="clone_always",
        vad_mode="speaker_fast",
        phrases={"项目A": "Project A"},
    )
    assert upd["session"]["enable_voice_clone"] is True
    assert upd["session"]["voice_clone_options"] == {"frequency": "always"}
    assert upd["session"]["audio"]["input"]["turn_detection"]["type"] == "speaker_detection"
    assert upd["session"]["audio"]["input"]["turn_detection"]["silence_duration_ms"] == 750


def test_deacon_meeting_minutes_prompt_and_summarize_endpoint(monkeypatch):
    client = TestClient(server.app)

    # 1. /host HTML renders the Meeting Minutes card and 4 bottom action buttons in exact order
    res_host = client.get("/host")
    assert res_host.status_code == 200
    html = res_host.text
    for elem_id in (
        'id="minutesCard"',
        'id="generateMinutesBtn"',
        'id="minutesEditor"',
        'id="translateMinutesBtn"',
        'id="minutesEnEditor"',
        'id="rawTranscriptEditor"',
        'id="copyMinutesBtn"',
        'id="copyEnMinutesBtn"',
        'id="copyBilingualMinutesBtn"',
        'id="shareMinutesBtn"',
    ):
        assert elem_id in html
    assert 'id="downloadMinutesBtn"' not in html
    assert 'id="copyRawTranscriptBtn"' not in html
    # Exact bottom button order: 复制中文版 -> 复制英文版 -> 复制中英合集 -> 分享中英合集
    pos_zh = html.index('id="copyMinutesBtn"')
    pos_en = html.index('id="copyEnMinutesBtn"')
    pos_bi = html.index('id="copyBilingualMinutesBtn"')
    pos_sh = html.index('id="shareMinutesBtn"')
    assert pos_zh < pos_en < pos_bi < pos_sh
    assert "🇨🇳 复制中文版" in html
    assert "🇺🇸 复制英文版" in html
    assert "🇨🇳🇺🇸 复制中英合集" in html
    assert "🌐 分享中英合集" in html

    # 2. Prompt builder formats bilingual / zh / en Deacon Meeting Minutes templates accurately
    p_bi = server.build_meeting_summary_prompt(
        "[19:05] 张执事：下周六维修教会停车场灯具，预算500美元。",
        language="bilingual",
        meeting_title="2026-12-02 执事会",
        meeting_date="2026-12-02",
    )
    assert "中英双语对照" in p_bi
    assert "In-person Attendee" in p_bi
    assert "Action Items" in p_bi
    assert "预算500美元" in p_bi

    p_zh = server.build_meeting_summary_prompt("讨论主日学教室安排", language="zh")
    assert "简体中文" in p_zh
    assert "现场出席" in p_zh
    assert "待办事项" in p_zh

    p_en = server.build_meeting_summary_prompt("Discuss parking lot lights", language="en")
    assert "Deacon Meeting Minutes" in p_en
    assert "In-person Attendee" in p_en
    assert "Action Items" in p_en

    # 3. /api/meeting/summarize rejects unauthorized external calls (403) and tiny transcripts (400)
    monkeypatch.setenv("HOST_PIN", "2468")
    r_unauth = client.post(
        "/api/meeting/summarize",
        headers={"X-Forwarded-For": "203.0.113.10"},
        json={"transcript": "这是一段足够长的执事会讨论记录内容"},
    )
    assert r_unauth.status_code == 403

    r_short = client.post("/api/meeting/summarize", json={"transcript": "hi"})
    assert r_short.status_code == 400

    # 4. Successful summary response with mocked LLM backend
    async def fake_generate(transcript, **kwargs):
        assert "停车场" in transcript
        assert kwargs["language"] == "bilingual"
        return {
            "summary": "# 执事会纪要\n## 待办事项\n- [ ] 修缮停车场灯具 ｜ 负责人：张执事 ｜ 截止：下周六",
            "provider": "gemini",
            "model": "gemini-2.5-flash",
        }

    monkeypatch.setattr(server, "generate_meeting_summary", fake_generate)
    r_ok = client.post(
        "/api/meeting/summarize",
        json={
            "transcript": "[19:05] 张执事：下周六维修教会停车场灯具，预算500美元。",
            "language": "bilingual",
            "title": "2026-12-02 执事会",
        },
    )
    assert r_ok.status_code == 200
    body = r_ok.json()
    assert body["status"] == "ok"
    assert body["model"] == "gemini-2.5-flash"
    assert "修缮停车场灯具" in body["summary"]

    # 5. /api/meeting/translate converts edited Chinese minutes into English cleanly
    async def fake_translate(text, **kwargs):
        assert "停车场" in text
        assert kwargs["target_language"] == "en"
        return {
            "translation": "# Deacon Board Minutes\n## Action Items\n- [ ] Repair parking lot lights",
            "provider": "gemini",
            "model": "gemini-2.5-flash",
        }

    monkeypatch.setattr(server, "translate_meeting_minutes", fake_translate)
    r_tr = client.post(
        "/api/meeting/translate",
        json={"text": "# 执事会纪要\n- [ ] 修缮停车场灯具", "target_language": "en"},
    )
    assert r_tr.status_code == 200
    assert "Repair parking lot lights" in r_tr.json()["translation"]


def test_scripture_card_auto_clears_after_inactivity_and_resets_on_new_card(monkeypatch):
    import time

    assert server.BroadcastHub.SCRIPTURE_AUTO_CLEAR_SECONDS == 60.0

    monkeypatch.setattr(server.broadcast_hub, "SCRIPTURE_AUTO_CLEAR_SECONDS", 0.4)
    server.broadcast_hub.room_pin = ""
    server.broadcast_hub.public_url = ""
    client = TestClient(server.app)

    preloaded = (
        "Romans 8:1 There is therefore now no condemnation for those who are in Christ Jesus.\n"
        "John 3:16 For God so loved the world, that he gave his only Son."
    )

    def wait_for_type(ws, target_type):
        for _ in range(10):
            m = ws.receive_json()
            if m.get("type") == target_type:
                return m
        raise AssertionError(f"Did not receive {target_type}")

    with client.websocket_connect("/ws/broadcast") as sb_ws:
        assert sb_ws.receive_json()["type"] == "listener_count"
        sb_ws.send_json(
            {
                "type": "broadcast_start",
                "model": "qwen3.8-livetranslate-flash-realtime",
                "direction": "zh-en",
                "transport": "webrtc",
                "bible_version": "ESV",
                "scripture_passage": preloaded,
                "scripture_auto_detect": True,
            }
        )

        with client.websocket_connect("/ws/listen") as phone1:
            w1 = phone1.receive_json()
            assert w1["type"] == "welcome"
            assert w1["active_scripture"] is None

            # 1. Trigger first scripture card (Romans 8:1)
            sb_ws.send_json(
                {
                    "type": "input_transcript_replace",
                    "turn_id": 1,
                    "text": "请翻开罗马书第八章第一节",
                    "stash": "",
                }
            )
            sb_card1 = wait_for_type(sb_ws, "scripture_card")
            ph_card1 = wait_for_type(phone1, "scripture_card")
            assert sb_card1["reference"] == "Romans 8:1"
            assert sb_card1["auto_clear_ms"] == 400
            assert ph_card1["reference"] == "Romans 8:1"
            assert ph_card1["auto_clear_ms"] == 400

            # 2. Wait ~0.20s and trigger a NEW scripture card (John 3:16) -> resets countdown!
            time.sleep(0.20)
            sb_ws.send_json(
                {
                    "type": "input_transcript_replace",
                    "turn_id": 2,
                    "text": "再看约翰福音三章十六节",
                    "stash": "",
                }
            )
            sb_card2 = wait_for_type(sb_ws, "scripture_card")
            ph_card2 = wait_for_type(phone1, "scripture_card")
            assert sb_card2["reference"] == "John 3:16"
            assert ph_card2["reference"] == "John 3:16"

            # 3. Pass card 1's original 0.40s mark (~0.24s after card 2): card 2 must STILL be active
            time.sleep(0.24)
            assert server.broadcast_hub.active_scripture is not None
            assert server.broadcast_hub.active_scripture["reference"] == "John 3:16"

            # Late-joining listener gets remaining auto_clear_ms (<= 400)
            with client.websocket_connect("/ws/listen") as phone2:
                w2 = phone2.receive_json()
                assert w2["type"] == "welcome"
                assert w2["active_scripture"]["reference"] == "John 3:16"
                assert 1 <= w2["active_scripture"]["auto_clear_ms"] <= 400

            # 4. No new scripture arrives -> card 2 auto-clears across soundbooth & listeners
            sb_clear = wait_for_type(sb_ws, "scripture_clear")
            ph_clear = wait_for_type(phone1, "scripture_clear")
            assert sb_clear["type"] == "scripture_clear"
            assert ph_clear["type"] == "scripture_clear"
            assert server.broadcast_hub.active_scripture is None

            # 5. Late-joining listener after auto-clear receives active_scripture=None
            with client.websocket_connect("/ws/listen") as phone3:
                w3 = phone3.receive_json()
                assert w3["type"] == "welcome"
                assert w3["active_scripture"] is None


def test_long_meeting_bilingual_compaction_and_map_reduce_summary(monkeypatch):
    import asyncio

    # 1. Bilingual compaction keeps Chinese original for zh summary while preserving English-only turns
    raw_bilingual = "\n".join(
        [
            "[19:00] 牧师分享教会年度预算五千美元  ||  Pastor shared the church annual budget of $5,000.",
            "[19:02] English speaker confirms parking lot schedule  ||  English speaker confirms parking lot schedule",
            "[19:03] Brother John asks about youth camp date.",
            "[19:05] 预算通过  ||  Budget approved",
        ]
    )
    zh_compact = server.compact_meeting_transcript(raw_bilingual, language="zh")
    assert "牧师分享教会年度预算五千美元" in zh_compact
    assert "Pastor shared" not in zh_compact
    assert "English speaker confirms parking lot schedule" in zh_compact
    assert "Brother John asks about youth camp date." in zh_compact
    assert "预算通过" in zh_compact
    assert "||" not in zh_compact

    en_compact = server.compact_meeting_transcript(raw_bilingual, language="en")
    assert "Pastor shared the church annual budget" in en_compact
    assert "牧师分享" not in en_compact

    bi_compact = server.compact_meeting_transcript(raw_bilingual, language="bilingual")
    assert "||" in bi_compact

    # 2. Chunk splitter preserves 100% of early, middle, and late lines with overlap
    lines = [f"[19:{i % 60:02d}] 第{i}句会议发言内容：讨论教会事工与财务细节。" for i in range(120)]
    chunks = server.split_transcript_into_chunks("\n".join(lines), max_chars=1200, overlap_lines=2)
    assert len(chunks) >= 3
    assert "第0句会议发言内容" in chunks[0]
    assert "第119句会议发言内容" in chunks[-1]

    # 3. Map-Reduce summarization on a simulated 3.5-hour meeting preserves early, middle, and late topics
    monkeypatch.setattr(server, "MEETING_SINGLE_PASS_MAX_CHARS", 1800)
    monkeypatch.setattr(server, "MEETING_CHUNK_MAX_CHARS", 1200)

    early_block = "[19:05] 张牧师：第一项议题，停车场修缮预算5000美元  ||  Pastor Zhang: Item 1, parking lot budget $5,000.\n"
    filler_1 = "\n".join(
        f"[19:{10 + (i % 45):02d}] 弟兄姊妹继续讨论第一小时教会行政安排细节第{i}条  ||  Detailed English translation filler {i}."
        for i in range(45)
    )
    middle_block = "\n[20:45] 李执事：第二项议题，儿童主日学搬迁至B201教室  ||  Deacon Li: Item 2, Sunday school moves to B201.\n"
    filler_2 = "\n".join(
        f"[21:{i % 55:02d}] 同工讨论中段牧养与团契跟进事项第{i}条  ||  More English translation filler {i}."
        for i in range(45)
    )
    late_block = "\n[22:25] 王姊妹：最后议题，下月15日举行受洗礼  ||  Sister Wang: Final item, baptism service on the 15th."

    long_transcript = early_block + filler_1 + middle_block + filler_2 + late_block

    seen_prompts: list[str] = []

    async def fake_call_text_llm(prompt, **kwargs):
        seen_prompts.append(prompt)
        if "全程分段要点" in prompt:
            # Stage 2 (Merge): verify ALL three time periods made it into the final merge prompt
            assert "停车场修缮预算5000美元" in prompt
            assert "儿童主日学搬迁至B201教室" in prompt
            assert "下月15日举行受洗礼" in prompt
            return (
                "执事会会议纪要\n1. 停车场修缮预算5000美元\n2. 儿童主日学搬迁至B201教室\n3. 下月15日举行受洗礼",
                "gemini",
                "gemini-3.5-flash-lite",
            )
        # Stage 1 (Map): echo key markers found in this segment
        found = []
        for marker in ("停车场修缮预算5000美元", "儿童主日学搬迁至B201教室", "下月15日举行受洗礼"):
            if marker in prompt:
                found.append(marker)
        return ("本段要点：" + "；".join(found or ["常规行政讨论"])), "gemini", "gemini-3.5-flash-lite"

    monkeypatch.setattr(server, "_call_text_llm", fake_call_text_llm)

    res = asyncio.run(
        server.generate_meeting_summary(
            long_transcript,
            language="zh",
            meeting_title="执事会3.5小时长会",
            meeting_date="2026-12-27",
        )
    )
    assert res["chunk_count"] >= 3
    assert len(seen_prompts) == res["chunk_count"] + 1  # N map calls + 1 merge call
    assert "停车场修缮预算5000美元" in res["summary"]
    assert "儿童主日学搬迁至B201教室" in res["summary"]
    assert "下月15日举行受洗礼" in res["summary"]

    # 4. Long meeting minutes translation splits cleanly without truncating the tail
    monkeypatch.setattr(server, "MEETING_TRANSLATE_CHUNK_MAX_CHARS", 1200)
    long_minutes = "\n".join(
        [f"{i}. 议题{i}：详细讨论内容与具体决议安排。" for i in range(1, 90)]
        + ["90. 最后议题：年度感恩聚餐安排。"]
    )
    tr_calls: list[str] = []

    async def fake_translate_llm(prompt, **kwargs):
        tr_calls.append(prompt)
        return f"EN_PART_{len(tr_calls)}", "gemini", "gemini-3.5-flash-lite"

    monkeypatch.setattr(server, "_call_text_llm", fake_translate_llm)
    tr_res = asyncio.run(server.translate_meeting_minutes(long_minutes, target_language="en"))
    assert len(tr_calls) >= 2
    assert "年度感恩聚餐安排" in tr_calls[-1]
    assert "EN_PART_1" in tr_res["translation"]
    assert f"EN_PART_{len(tr_calls)}" in tr_res["translation"]


