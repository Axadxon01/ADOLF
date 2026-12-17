import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("ADOLF_DB", str(tmp_path / "t.db"))
    monkeypatch.setenv("ADOLF_ACCESS_CODE", "sir-kod-123")
    monkeypatch.setenv("ADOLF_SECRET", "test-secret")
    import security
    security._failures.clear()


def test_database_roundtrip_and_no_eval():
    import database
    assert database.get_user_data("u1") == {}
    database.save_user_data("u1", {"tasks": [{"task": "a"}]})
    database.update_user_data("u1", history=[1])
    assert database.get_user_data("u1") == {"tasks": [{"task": "a"}], "history": [1]}
    # eski eval() zaifligi: zararli matn kod sifatida bajarilmasligi kerak
    conn = database._connect()
    conn.execute("UPDATE users SET data = ? WHERE user_id = 'u1'", ("__import__('os').system('echo hacked')",))
    conn.commit(); conn.close()
    assert database.get_user_data("u1") == {}


def test_user_id_validation():
    import database
    with pytest.raises(ValueError):
        database.get_user_data("a'; DROP TABLE users;--")


def test_access_code_and_lockout():
    import security
    assert security.check_access_code("sir-kod-123", "ip1")
    for _ in range(security.MAX_FAILED_ATTEMPTS):
        assert not security.check_access_code("x", "ip2")
    assert security.is_locked("ip2")
    assert not security.check_access_code("sir-kod-123", "ip2")  # qulf paytida to'g'ri kod ham o'tmaydi


def test_access_code_not_configured(monkeypatch):
    import security
    monkeypatch.delenv("ADOLF_ACCESS_CODE")
    assert not security.access_configured()
    assert not security.check_access_code("", "ip3")


def test_token_valid_tampered_expired():
    import security
    t = security.create_token("owner")
    assert security.verify_token(t) == "owner"
    assert security.verify_token(t[:-2] + "xx") is None
    assert security.verify_token("garbage") is None
    assert security.verify_token(security.create_token("owner", ttl=-1)) is None


def test_ai_core_chat_memory(monkeypatch):
    import ai_core, database
    calls = []
    monkeypatch.setattr(ai_core, "complete", lambda m, max_tokens=600: calls.append(m) or "javob")
    assert ai_core.chat("owner", "salom") == "javob"
    assert ai_core.chat("owner", "yana") == "javob"
    assert len(calls[1]) == 4  # system + oldingi 2 xabar + yangi savol
    assert len(database.get_user_data("owner")["history"]) == 4
    ai_core.clear_history("owner")
    assert database.get_user_data("owner")["history"] == []


def test_missing_api_key(monkeypatch):
    import ai_core
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(ai_core.AIConfigError):
        ai_core.get_ai_response("salom")


def test_sentiment_parsing(monkeypatch):
    import ai_core
    monkeypatch.setattr(ai_core, "complete", lambda m, max_tokens=600: 'Mana: {"label": "pozitiv", "score": 0.8, "izoh": "yaxshi"}')
    assert ai_core.sentiment("zo'r")["label"] == "pozitiv"
    monkeypatch.setattr(ai_core, "complete", lambda m, max_tokens=600: "tushunarsiz")
    assert ai_core.sentiment("x")["label"] == "noma'lum"


def test_server_flow(monkeypatch):
    from fastapi.testclient import TestClient
    import ai_core, server
    monkeypatch.setattr(ai_core, "complete", lambda m, max_tokens=600: "AI javobi")
    monkeypatch.setattr(ai_core, "agent_chat", lambda msgs, memory=None, tz="": {"reply": "AI javobi", "actions": []})
    c = TestClient(server.app)
    assert c.get("/health").json()["login_configured"] is True
    assert c.post("/api/chat", json={"message": "salom"}).status_code == 401
    assert c.post("/api/login", json={"code": "noto'g'ri"}).status_code == 401
    token = c.post("/api/login", json={"code": "sir-kod-123"}).json()["token"]
    h = {"Authorization": f"Bearer {token}"}
    assert c.post("/api/chat", json={"message": "salom"}, headers=h).json() == {"reply": "AI javobi", "actions": [], "response": "AI javobi"}
    assert c.post("/api/chat", json={"message": ""}, headers=h).status_code == 422
    assert c.post("/api/chat", json={"message": "x" * 5000}, headers=h).status_code == 422
    assert c.post("/api/chat", json={"message": "a"}, headers={"Authorization": "Bearer yolgon"}).status_code == 401


def test_pdf_library_is_served_as_modules():
    """PDF.js 6 is an ES module: index.html loads it through pdf-loader.js, and the server must send
    .mjs as JavaScript or the browser refuses it (then PDF reading silently stops working)."""
    from fastapi.testclient import TestClient
    import server
    c = TestClient(server.app)
    page = c.get("/").text
    assert '<script type="module" src="/pdf-loader.js"></script>' in page and "pdf.min.js" not in page
    for path in ("/pdf-loader.js", "/vendor/pdf.min.mjs", "/vendor/pdf.worker.min.mjs"):
        r = c.get(path)
        assert r.status_code == 200 and "javascript" in r.headers["content-type"], path
    assert c.get("/vendor/pdf.min.js").status_code == 404  # the old 3.x build with the font-eval hole is gone


def test_server_login_lockout():
    from fastapi.testclient import TestClient
    import server
    c = TestClient(server.app)
    codes = [c.post("/api/login", json={"code": "x"}).status_code for _ in range(7)]
    assert codes[:5] == [401] * 5 and codes[-1] == 429


def test_streamlit_app_login_gate():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(os.path.join(os.path.dirname(__file__), "..", "main.py"), default_timeout=30).run()
    assert not at.exception
    assert at.text_input[0].label == "Kirish kodi"
    at.text_input[0].set_value("noto'g'ri"); at.button[0].click(); at.run()
    assert any("Noto'g'ri" in e.value for e in at.error)
    at.text_input[0].set_value("sir-kod-123"); at.button[0].click(); at.run()
    assert not at.exception
    assert at.sidebar.selectbox[0].options[0] == "AI Chat"
    for page in at.sidebar.selectbox[0].options:
        at.sidebar.selectbox[0].select(page).run()
        assert not at.exception, page


def _client(monkeypatch):
    from fastapi.testclient import TestClient
    import ai_core, server
    server._hits.clear()
    monkeypatch.setattr(ai_core, "complete", lambda m, max_tokens=600: "AI javobi")
    monkeypatch.setattr(ai_core, "agent_chat", lambda msgs, memory=None, tz="": {"reply": "AI javobi", "actions": []})
    c = TestClient(server.app)
    token = c.post("/api/login", json={"code": "sir-kod-123"}).json()["token"]
    return c, {"Authorization": f"Bearer {token}"}


def test_chat_with_messages_list(monkeypatch):
    c, h = _client(monkeypatch)
    ok = c.post("/api/chat", json={"messages": [{"role": "user", "content": "salom"}]}, headers=h)
    assert ok.json()["reply"] == "AI javobi"
    bad = c.post("/api/chat", json={"messages": [{"role": "assistant", "content": "x"}]}, headers=h)
    assert bad.status_code == 400
    assert c.post("/api/chat", json={"messages": [{"role": "system", "content": "x"}]}, headers=h).status_code == 422
    assert c.post("/api/chat", json={}, headers=h).status_code == 422


def test_tools_endpoint(monkeypatch):
    c, h = _client(monkeypatch)
    assert c.post("/api/tools", json={"action": "translate", "text": "hi", "target": "uz"}, headers=h).json() == {"result": "AI javobi"}
    assert c.post("/api/tools", json={"action": "translate", "text": "hi", "target": "xx"}, headers=h).status_code == 400
    assert c.post("/api/tools", json={"action": "rm -rf", "text": "x"}, headers=h).status_code == 422
    assert c.post("/api/tools", json={"action": "code", "text": "sort"}, headers=h).json() == {"result": "AI javobi"}
    assert c.post("/api/tools", json={"action": "summarize", "text": "uzun matn"}, headers=h).status_code == 200
    assert c.post("/api/tools", json={"action": "code", "text": "x"}).status_code == 401


def test_vision_validation(monkeypatch):
    import ai_core
    c, h = _client(monkeypatch)
    monkeypatch.setattr(ai_core, "describe_image", lambda raw, mime: f"{mime}:{len(raw)}")
    png = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
    assert c.post("/api/vision", json={"image": png}, headers=h).json()["result"].startswith("image/png:")
    assert c.post("/api/vision", json={"image": "http://evil/x.png"}, headers=h).status_code == 400
    assert c.post("/api/vision", json={"image": "data:image/svg+xml;base64,PHN2Zz4="}, headers=h).status_code == 400


def test_speak_returns_audio(monkeypatch):
    import ai_core
    c, h = _client(monkeypatch)
    monkeypatch.setattr(ai_core, "speak", lambda text: b"ID3-fake-mp3")
    r = c.post("/api/speak", json={"text": "salom"}, headers=h)
    assert r.status_code == 200 and r.headers["content-type"] == "audio/mpeg" and r.content == b"ID3-fake-mp3"
    assert c.post("/api/speak", json={"text": ""}, headers=h).status_code == 422
    assert c.post("/api/speak", json={"text": "x" * 2000}, headers=h).status_code == 422


def test_ai_error_is_explained(monkeypatch):
    import ai_core, openai, httpx
    c, h = _client(monkeypatch)
    def boom(msgs, memory=None, tz=""):
        raise openai.RateLimitError("quota", response=httpx.Response(429, request=httpx.Request("POST", "http://x")), body=None)
    monkeypatch.setattr(ai_core, "agent_chat", boom)
    r = c.post("/api/chat", json={"messages": [{"role": "user", "content": "a"}]}, headers=h)
    assert r.status_code == 502 and "balansi" in r.json()["detail"]


def test_rate_limit(monkeypatch):
    c, h = _client(monkeypatch)
    codes = [c.post("/api/chat", json={"message": "a"}, headers=h).status_code for _ in range(32)]
    assert codes[:30] == [200] * 30 and codes[-1] == 429


def test_static_ui_and_security_headers():
    from fastapi.testclient import TestClient
    import server
    c = TestClient(server.app)
    r = c.get("/")
    assert r.status_code == 200 and "ADOLF" in r.text
    assert "script-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["x-frame-options"] == "DENY"
    for path in ("/app.js", "/hud.js", "/styles.css", "/favicon.svg"):
        assert c.get(path).status_code == 200, path
    assert c.get("/api/chat").status_code in (404, 405)
    assert c.get("/../server.py").status_code in (404, 400)
    assert "ai_core" not in c.get("/server.py").text  # manba kod ochiq emas


# ---------- asboblar va agent rejimi ----------
def test_calculator_safe():
    import tools
    assert tools.calculate("2+2*3") == "8"
    assert tools.calculate("10/4") == "2.5"
    assert tools.calculate("2^10") == "1024"
    for bad in ("__import__('os').system('ls')", "9**9**9", "1/0", "abs(1)", "", "a+1"):
        with pytest.raises(tools.ToolError):
            tools.calculate(bad)


def test_weather_parsing_and_cache(monkeypatch):
    import tools
    tools._cache.clear()
    calls = []
    def fake(url, params, timeout=8.0):
        calls.append(url)
        if "geocod" in url or "search" in url:
            return {"results": [{"latitude": 39.65, "longitude": 66.96, "name": "Samarkand"}]}
        return {"current": {"temperature_2m": 7.6, "apparent_temperature": 5.2, "relative_humidity_2m": 71, "weather_code": 2, "wind_speed_10m": 10.8, "is_day": 1}}
    monkeypatch.setattr(tools, "_fetch_json", fake)
    w = tools.get_weather("Samarqand")
    assert w["city"] == "Samarkand" and w["temp"] == 8 and w["description"] == "qisman bulutli" and w["wind"] == 3.0
    n = len(calls); tools.get_weather("Samarqand"); assert len(calls) == n  # keshdan
    tools._cache.clear()
    monkeypatch.setattr(tools, "_fetch_json", lambda *a, **k: {"results": []})
    with pytest.raises(tools.ToolError):
        tools.get_weather("Yo'qShahar")


def test_weather_endpoint(monkeypatch):
    import tools
    c, h = _client(monkeypatch)
    monkeypatch.setattr(tools, "get_weather", lambda city="": {"city": city or "Toshkent", "temp": 8})
    assert c.get("/api/weather?city=Buxoro", headers=h).json()["city"] == "Buxoro"
    assert c.get("/api/weather").status_code == 401
    def boom(city=""): raise tools.ToolError("yo'q")
    monkeypatch.setattr(tools, "get_weather", boom)
    assert c.get("/api/weather", headers=h).status_code == 502


class _Fn:
    def __init__(self, name, args): self.name, self.arguments = name, args
class _Call:
    def __init__(self, id, name, args): self.id, self.function = id, _Fn(name, args)
class _Msg:
    def __init__(self, content=None, calls=None): self.content, self.tool_calls = content, calls
class _Resp:
    def __init__(self, msg): self.choices = [type("C", (), {"message": msg})()]
class _FakeClient:
    def __init__(self, script): self.script, self.seen = list(script), []; self.chat = type("X", (), {"completions": self})()
    def create(self, **kw):
        self.seen.append(kw); return _Resp(self.script.pop(0))


def test_agent_tool_loop(monkeypatch):
    import ai_core, json
    fake = _FakeClient([
        _Msg(calls=[_Call("1", "set_timer", json.dumps({"seconds": 300, "label": "choy"})),
                    _Call("2", "calculate", json.dumps({"expression": "12*12"})),
                    _Call("3", "add_task", json.dumps({"text": "non olish"})),
                    _Call("4", "open_media", json.dumps({"platform": "youtube", "query": "Navoiy"}))]),
        _Msg(content="Tayyor, janob."),
    ])
    monkeypatch.setattr(ai_core, "_client", lambda: fake)
    out = ai_core.agent_chat([{"role": "user", "content": "5 daqiqaga taymer"}], memory=["Ismi Axad"], tz="Asia/Tashkent")
    assert out["reply"] == "Tayyor, janob."
    kinds = [a["type"] for a in out["actions"]]
    assert kinds == ["timer", "task", "open"]
    assert out["actions"][0] == {"type": "timer", "seconds": 300, "label": "choy"}
    assert "youtube.com/results?search_query=Navoiy" in out["actions"][2]["url"]
    second = fake.seen[1]["messages"]
    tool_msgs = [m for m in second if m["role"] == "tool"]
    assert json.loads(tool_msgs[1]["content"]) == {"result": "144"}
    assert "Ismi Axad" in fake.seen[0]["messages"][0]["content"]


def test_agent_bad_args_and_timer_bounds(monkeypatch):
    import ai_core
    fake = _FakeClient([
        _Msg(calls=[_Call("1", "set_timer", "{buzuq json"), _Call("2", "set_timer", '{"seconds": 99999999}'), _Call("3", "nomalum", "{}")]),
        _Msg(content="ok"),
    ])
    monkeypatch.setattr(ai_core, "_client", lambda: fake)
    out = ai_core.agent_chat([{"role": "user", "content": "x"}])
    assert out["reply"] == "ok"
    assert [a["seconds"] for a in out["actions"]] == [1, 86400]  # buzuq JSON -> bo'sh argumentlar -> 1 soniya


def test_agent_falls_back_when_tools_unsupported(monkeypatch):
    import ai_core, openai, httpx
    class Bad:
        chat = type("X", (), {"completions": type("Y", (), {"create": staticmethod(lambda **kw: (_ for _ in ()).throw(openai.BadRequestError("no tools", response=httpx.Response(400, request=httpx.Request("POST", "http://x")), body=None)))})()})()
    monkeypatch.setattr(ai_core, "_client", lambda: Bad())
    monkeypatch.setattr(ai_core, "complete", lambda m, max_tokens=600: "oddiy javob")
    assert ai_core.agent_chat([{"role": "user", "content": "x"}]) == {"reply": "oddiy javob", "actions": []}


def test_chat_endpoint_passes_actions_and_memory(monkeypatch):
    import ai_core
    c, h = _client(monkeypatch)
    seen = {}
    def fake(msgs, memory=None, tz=""):
        seen.update(memory=memory, tz=tz)
        return {"reply": "bajarildi", "actions": [{"type": "timer", "seconds": 60, "label": "x"}]}
    monkeypatch.setattr(ai_core, "agent_chat", fake)
    r = c.post("/api/chat", json={"messages": [{"role": "user", "content": "a"}], "memory": ["Ismi Axad"], "tz": "Asia/Tashkent"}, headers=h).json()
    assert r["actions"][0]["type"] == "timer" and seen == {"memory": ["Ismi Axad"], "tz": "Asia/Tashkent"}
    assert c.post("/api/chat", json={"messages": [{"role": "user", "content": "a"}], "memory": ["x"] * 21}, headers=h).status_code == 422
