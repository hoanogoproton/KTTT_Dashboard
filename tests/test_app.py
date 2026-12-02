import re, json, shutil, zipfile, io
from pathlib import Path
from app import create_app, connect

def make_app(tmp_path):
    source = tmp_path / "output"
    shutil.copytree(Path(__file__).resolve().parents[1] / "sample_output", source)
    app = create_app(source, tmp_path / "dashboard.db", password="test-password-123", start_scanner=False)
    app.config["TESTING"] = True
    client = app.test_client()
    client.get("/login")
    with client.session_transaction() as session: token = session["csrf"]
    response = client.post("/login", data={"csrf": token, "password":"test-password-123"})
    assert response.status_code == 302
    with client.session_transaction() as session: token = session["csrf"]
    return app, client, token

def test_sample_counts_and_link(tmp_path):
    app,c,t=make_app(tmp_path)
    s=c.get("/api/stats").get_json()
    assert s["total"]==120 and s["with_video"]==1 and s["without_video"]==119
    assert s["pending"]==120 and not s["errors"]
    i=c.get("/api/events?limit=1").get_json()["items"][0]
    assert i["occurred_at"]=="2026-12-02T15:54:40"
    assert i["event_uuid"]=="5acb3dc56cda460e92795c7a3b137c5c"
    assert len(i["media"])==2

def test_review_audit_rescan_and_conflict(tmp_path):
    app,c,t=make_app(tmp_path)
    i=c.get("/api/events?limit=1").get_json()["items"][0]
    app.extensions["store"].scan()
    # A routine scan must not change the optimistic review version.
    after=c.get("/api/events/"+i["id"]).get_json()
    assert after["updated_at"]==i["updated_at"]
    body={"status":"Đã xác nhận","note":"Đã xem clip","version":i["updated_at"]}
    r=c.patch("/api/events/"+i["id"],json=body,headers={"X-CSRF-Token":t})
    assert r.status_code==200 and len(r.get_json()["audit"])==1
    assert c.patch("/api/events/"+i["id"],json=body,headers={"X-CSRF-Token":t}).status_code==409
    app.extensions["store"].scan()
    i=c.get("/api/events/"+i["id"]).get_json()
    assert i["status"]=="Đã xác nhận" and i["source_status"]=="Chờ xác minh"

def test_media_range_auth_and_path_guard(tmp_path):
    app,c,t=make_app(tmp_path)
    i=c.get("/api/events?limit=1").get_json()["items"][0]
    media=next(m for m in i["media"] if m["kind"]=="video")
    r=c.get(media["url"],headers={"Range":"bytes=0-99"})
    assert r.status_code==206 and len(r.data)==100
    assert c.get("/media/"+i["id"]+"/../../app.py").status_code==404
    assert app.test_client().get(media["url"]).status_code==401
    assert c.post("/api/rescan").status_code==403

def test_export_filter_and_preserve_history(tmp_path):
    app,c,t=make_app(tmp_path)
    assert c.get("/api/events?from=2026-12-03").get_json()["total"]==0
    response=c.get("/api/export")
    assert response.status_code==200
    import openpyxl
    wb=openpyxl.load_workbook(io.BytesIO(response.data))
    assert wb.active.max_row==121
    store=app.extensions["store"]
    for p in store.output.rglob("*.xlsx"): p.unlink()
    store.scan()
    assert c.get("/api/events").get_json()["total"]==120
    assert c.get("/api/events?present=1").get_json()["total"]==0
    assert c.get("/api/stats").get_json()["with_video"]==1

def test_duplicate_timestamp_does_not_guess(tmp_path):
    app,c,t=make_app(tmp_path)
    store=app.extensions["store"]
    path=next(store.output.rglob("*.xlsx"))
    import openpyxl
    wb=openpyxl.load_workbook(path)
    wb.active.append(["15:54:40","TTD2","ttd2","Chờ xác minh"])
    wb.save(path); wb.close()
    store.scan()
    items=c.get("/api/events?limit=100").get_json()["items"]
    same=[i for i in items if i["occurred_at"]=="2026-12-02T15:54:40"]
    assert len(same)==3
    assert sum(i["has_video"] for i in same)==1
    assert next(i for i in same if i["has_video"])["source"]=="media_ambiguous"

def test_h264_preview(tmp_path):
    import time, pytest, subprocess
    if not shutil.which("ffmpeg"): pytest.skip("FFmpeg not installed")
    app,c,t=make_app(tmp_path)
    i=c.get("/api/events?limit=1").get_json()["items"][0]
    media=next(m for m in i["media"] if m["kind"]=="video")
    from urllib.parse import urlencode
    url="/api/events/"+i["id"]+"/preview?"+urlencode({"relative":media["path"]})
    r=c.post(url,headers={"X-CSRF-Token":t})
    assert r.status_code==202
    deadline=time.time()+60
    while time.time()<deadline:
        state=c.get(url).get_json()
        if state["state"] in {"ready","error"}: break
        time.sleep(.1)
    assert state["state"]=="ready",state
    response=c.get(state["url"],headers={"Range":"bytes=0-99"})
    assert response.status_code==206 and len(response.data)==100
    cached=next((tmp_path/"video_cache").glob("*.mp4"))
    if shutil.which("ffprobe"):
        result=subprocess.run(["ffprobe","-v","quiet","-print_format","json","-show_streams",str(cached)],
                              capture_output=True,text=True,check=True)
        assert json.loads(result.stdout)["streams"][0]["codec_name"]=="h264"

def test_settings_defaults_and_no_password_disclosure(tmp_path, monkeypatch):
    monkeypatch.delenv("OUTPUT_DIR", raising=False)
    monkeypatch.delenv("DASHBOARD_PASSWORD", raising=False)
    monkeypatch.delenv("NETWORK_PASSWORD", raising=False)
    import app as app_module
    def offline(*args, **kwargs):
        raise ValueError("Network unavailable in isolated test")
    monkeypatch.setattr(app_module, "ensure_source", offline)
    app = create_app(database=tmp_path / "dashboard.db", start_scanner=False)
    client = app.test_client()
    assert client.get("/api/settings").status_code == 401
    client.get("/login")
    with client.session_transaction() as session: token = session["csrf"]
    assert client.post("/login", data={"csrf":token, "password":"1234"}).status_code == 302
    data = client.get("/api/settings").get_json()
    assert data["output_dir"] == r"\\172.17.108.135\pe\ttd3"
    assert data["network_password_set"]
    assert "Pe2011" not in client.get("/api/settings").get_data(as_text=True)
    saved = (tmp_path / "settings.sqlite3").read_bytes()
    assert b"Pe2011" not in saved and b'"password_hash": "1234"' not in saved
    assert app.extensions["store"].errors  # No LAN access in test sandbox.

def test_settings_csrf_and_current_password(tmp_path):
    app, client, token = make_app(tmp_path)
    assert client.post("/api/settings", json={"current_password":"test-password-123"}).status_code == 403
    response = client.post("/api/settings", json={"current_password":"wrong"},
                           headers={"X-CSRF-Token":token})
    assert response.status_code == 403
    assert client.post("/api/settings", json=[],
                       headers={"X-CSRF-Token":token}).status_code == 400

def test_password_change_persists_and_revokes_other_sessions(tmp_path):
    app, client, token = make_app(tmp_path)
    other = app.test_client()
    other.get("/login")
    with other.session_transaction() as session: other_token = session["csrf"]
    other.post("/login", data={"csrf":other_token, "password":"test-password-123"})
    result = client.post("/api/settings", json={"current_password":"test-password-123", "new_password":"5678"},
                         headers={"X-CSRF-Token":token})
    assert result.status_code == 200
    assert client.get("/api/settings").status_code == 200
    assert other.get("/api/settings").status_code == 401
    restarted = create_app(tmp_path/"output", tmp_path/"dashboard.db",
                           password="test-password-123", start_scanner=False)
    c = restarted.test_client()
    c.get("/login")
    with c.session_transaction() as session: t = session["csrf"]
    assert c.post("/login", data={"csrf":t, "password":"test-password-123"}).status_code == 200
    assert c.post("/login", data={"csrf":t, "password":"5678"}).status_code == 302

def test_switch_source_keeps_separate_review_history(tmp_path):
    app, client, token = make_app(tmp_path)
    first = client.get("/api/events?limit=1").get_json()["items"][0]
    response = client.patch("/api/events/"+first["id"],
                            json={"status":"Đã xác nhận", "note":"Nguồn cũ", "version":first["updated_at"]},
                            headers={"X-CSRF-Token":token})
    assert response.status_code == 200
    second = tmp_path / "second"
    shutil.copytree(tmp_path/"output", second)
    response = client.post("/api/settings",
                           json={"current_password":"test-password-123","output_dir":str(second)},
                           headers={"X-CSRF-Token":token})
    assert response.status_code == 200
    i = client.get("/api/events/"+first["id"]).get_json()
    assert i["status"] == "Chờ xác minh" and not i["audit"] and not i["note"]
    response = client.post("/api/settings",
                           json={"current_password":"test-password-123","output_dir":str(tmp_path/"output")},
                           headers={"X-CSRF-Token":token})
    assert response.status_code == 200
    i = client.get("/api/events/"+first["id"]).get_json()
    assert i["status"] == "Đã xác nhận" and len(i["audit"]) == 1 and i["note"] == "Nguồn cũ"

def test_invalid_source_does_not_save_or_create_folder(tmp_path):
    app, client, token = make_app(tmp_path)
    missing = tmp_path / "missing"
    old = client.get("/api/settings").get_json()["output_dir"]
    r = client.post("/api/settings",
                    json={"current_password":"test-password-123","output_dir":str(missing)},
                    headers={"X-CSRF-Token":token})
    assert r.status_code == 400 and not missing.exists()
    assert client.get("/api/settings").get_json()["output_dir"] == old
    assert client.get("/api/stats").get_json()["total"] == 120

def test_offline_scan_preserves_present_data(tmp_path):
    app, client, token = make_app(tmp_path)
    source = app.extensions["store"].output
    source.rename(tmp_path/"offline")
    assert not app.extensions["store"].scan()
    with connect(app.extensions["store"].database) as db:
        assert db.execute("SELECT COUNT(*) FROM events WHERE present=1").fetchone()[0] == 120
    # Password-only settings must still work when a share is unavailable.
    r = client.post("/api/settings", json={"current_password":"test-password-123","new_password":"5678"},
                    headers={"X-CSRF-Token":token})
    assert r.status_code == 200 and not r.get_json()["scan_ok"]

def test_network_settings_encrypted_and_passed_to_connector(tmp_path, monkeypatch):
    app, client, token = make_app(tmp_path)
    import app as app_module
    seen = []
    def fake_connect(path, username="", password="", force=False):
        seen.append((str(path), username, password, force))
        return Path(path)
    monkeypatch.setattr(app_module, "ensure_source", fake_connect)
    r = client.post("/api/settings",
                    json={"current_password":"test-password-123",
                          "network_username":r"DOMAIN\viewer", "network_password":"new-share-password"},
                    headers={"X-CSRF-Token":token})
    assert r.status_code == 200
    assert any(username == r"DOMAIN\viewer" and pwd == "new-share-password" and force
               for _, username, pwd, force in seen)
    assert b"new-share-password" not in (tmp_path/"settings.sqlite3").read_bytes()
    assert "new-share-password" not in client.get("/api/settings").get_data(as_text=True)
    r = client.post("/api/settings",
                    json={"current_password":"test-password-123","clear_network_password":True},
                    headers={"X-CSRF-Token":token})
    assert r.status_code == 200 and not r.get_json()["network_password_set"]

def test_settings_validation_and_ui(tmp_path):
    app, client, token = make_app(tmp_path)
    for body in [{"new_password":"123"}, {"output_dir":12}, {"network_password":[]}, {"output_dir":"relative/path"}]:
        r = client.post("/api/settings", json={"current_password":"test-password-123", **body},
                        headers={"X-CSRF-Token":token})
        assert r.status_code == 400
    html = client.get("/").get_data(as_text=True)
    assert 'id="settings-open"' in html and 'name="current_password"' in html
