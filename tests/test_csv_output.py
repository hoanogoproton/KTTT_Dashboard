"""CSV output v2 tests, using the user's five-event fixture."""
import csv
import io
import json
import shutil
import sqlite3
from pathlib import Path
from urllib.parse import urlencode

import openpyxl
import pytest
from app import Store, create_app, connect

def make_csv_app(tmp_path):
    source = tmp_path / "output"
    shutil.copytree(Path(__file__).resolve().parents[1] / "sample_output_csv", source)
    app = create_app(source, tmp_path / "dashboard.db", password="test-password-123",
                     start_scanner=False)
    app.config["TESTING"] = True
    client = app.test_client()
    client.get("/login")
    with client.session_transaction() as session:
        token = session["csrf"]
    assert client.post("/login", data={"csrf": token, "password":"test-password-123"}).status_code == 302
    with client.session_transaction() as session:
        token = session["csrf"]
    return app, client, token

def edit_csv(source, transform):
    path = next(source.rglob("*.csv"))
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fields = reader.fieldnames
        rows = list(reader)
    transform(rows)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    return path

def all_items(client):
    return client.get("/api/events?limit=100").get_json()["items"]

def test_new_sample_counts_explicit_paths_and_full_uuid(tmp_path):
    app, client, token = make_csv_app(tmp_path)
    stats = client.get("/api/stats").get_json()
    assert not stats["errors"]
    assert (stats["total"],stats["ok"],stats["ng"],stats["pending"]) == (5,1,4,4)
    assert (stats["with_video"],stats["without_video"]) == (4,1)
    assert stats["cameras"] == ["TTD2"]
    events = all_items(client)
    assert all(i["source"] == "csv" and len(i["media"]) == 2 for i in events)
    i = next(i for i in events if i["occurred_at"].endswith("08:54:48"))
    assert i["event_uuid"] == "9560dfc79cbd4be385d339bd3afb9829"
    assert i["cycle_uuid"] == "dd168adc940e45b3ac7ebd0e32285241"
    assert "Bước xảy ra: Chờ đóng dấu" in i["reason"]
    assert all("e572e871" in m["name"] and m["available"] for m in i["media"])
    missing = next(i for i in events if i["occurred_at"].endswith("08:30:51"))
    assert not missing["has_image"] and not missing["has_video"]
    assert all(not m["available"] for m in missing["media"])
    ok = next(i for i in events if i["process_status"] == "OK")
    assert ok["status"] == "Không áp dụng"

def test_result_reason_cycle_filters_and_export(tmp_path):
    app, client, token = make_csv_app(tmp_path)
    assert client.get("/api/events?result=OK").get_json()["total"] == 1
    assert client.get("/api/events?result=NG").get_json()["total"] == 4
    assert client.get("/api/events?"+urlencode({"q":"Sản phẩm vắng liên tục"})).get_json()["total"] == 2
    assert client.get("/api/events?q=2fd3ca7707f74c7da69cc1674785003f").get_json()["total"] == 1
    response = client.get("/api/export?result=OK")
    book = openpyxl.load_workbook(io.BytesIO(response.data))
    rows = list(book.active.values)
    assert len(rows) == 2
    header = list(rows[0])
    row = rows[1]
    assert row[header.index("Trạng thái (OK/NG)")] == "OK"
    assert row[header.index("Trạng thái xác minh")] == "Không áp dụng"
    assert "Hoàn tất đúng chuỗi" in row[header.index("Nguyên nhân")]
    assert row[header.index("Mã chu trình")] == "2fd3ca7707f74c7da69cc1674785003f"
    book.close()

def test_csv_review_survives_rescan_reorder_and_restart(tmp_path):
    app, client, token = make_csv_app(tmp_path)
    i = all_items(client)[1]
    response = client.patch("/api/events/"+i["id"],
        json={"status":"Đã xác nhận","note":"Đã xem clip","version":i["updated_at"]},
        headers={"X-CSRF-Token":token})
    assert response.status_code == 200
    reviewed = response.get_json()
    store = app.extensions["store"]
    for _ in range(2):
        assert store.scan()
        after = client.get("/api/events/"+i["id"]).get_json()
        assert after["updated_at"] == reviewed["updated_at"]
        assert after["event_uuid"] == i["event_uuid"]
        assert len(after["media"]) == 2
    edit_csv(store.output, lambda rows: rows.reverse())
    assert store.scan()
    after = client.get("/api/events/"+i["id"]).get_json()
    assert after["status"] == "Đã xác nhận" and after["note"] == "Đã xem clip"
    assert after["updated_at"] == reviewed["updated_at"]
    restarted = Store(store.output, store.database)
    assert restarted.scan()
    with connect(store.database) as db:
        row = db.execute("SELECT * FROM events WHERE id=?", (i["id"],)).fetchone()
        assert row["review_status"] == "Đã xác nhận"
        assert row["event_uuid"] == i["event_uuid"]
        assert db.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 5

def test_missing_media_appears_without_csv_change(tmp_path):
    app, client, token = make_csv_app(tmp_path)
    store = app.extensions["store"]
    i = next(i for i in all_items(client) if not i["has_video"])
    template = next(i for i in all_items(client) if i["has_video"])
    for target in i["media"]:
        source = next(m for m in template["media"] if m["kind"] == target["kind"])
        shutil.copyfile(store.output/source["path"], store.output/target["path"])
    assert store.scan()
    assert client.get("/api/stats").get_json()["with_video"] == 5
    for m in i["media"]:
        (store.output/m["path"]).unlink()
    assert store.scan()
    assert client.get("/api/stats").get_json()["with_video"] == 4
    assert client.get("/api/events").get_json()["total"] == 5

def test_csv_archived_history_no_media_duplicates(tmp_path):
    app, client, token = make_csv_app(tmp_path)
    store = app.extensions["store"]
    next(store.output.glob("*.csv")).unlink()
    assert store.scan()
    assert client.get("/api/events").get_json()["total"] == 5
    assert client.get("/api/events?present=1").get_json()["total"] == 0
    assert client.get("/api/stats").get_json()["with_video"] == 4
    # The same behavior must survive cache loss at application restart.
    restarted = Store(store.output, store.database)
    assert restarted.scan()
    with connect(store.database) as db:
        assert db.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 5

def test_broken_csv_keeps_last_good_data(tmp_path):
    app, client, token = make_csv_app(tmp_path)
    store = app.extensions["store"]
    path = next(store.output.glob("*.csv"))
    path.write_text('Thời gian,Camera\n"unfinished', encoding="utf-8-sig")
    assert store.scan()
    assert store.errors
    assert client.get("/api/events").get_json()["total"] == 5
    assert client.get("/api/stats").get_json()["with_video"] == 4
    assert client.get("/api/events?present=1").get_json()["total"] == 5

@pytest.mark.parametrize("unsafe", ["../outside.mp4", "/tmp/outside.mp4", r"C:\outside.mp4",
                                   r"..\outside.mp4"])
def test_csv_media_paths_cannot_escape_source(tmp_path, unsafe):
    app, client, token = make_csv_app(tmp_path)
    store = app.extensions["store"]
    edit_csv(store.output, lambda rows: rows[0].update({"Video":unsafe}))
    assert store.scan()
    assert store.errors and "Đường dẫn media" in store.errors[0]
    assert client.get("/api/events").get_json()["total"] == 5

def test_csv_duplicate_timestamps_explicit_media_not_ambiguous(tmp_path):
    app, client, token = make_csv_app(tmp_path)
    store = app.extensions["store"]
    def duplicate(rows):
        rows[2]["Thời gian"] = rows[1]["Thời gian"]
    edit_csv(store.output, duplicate)
    assert store.scan()
    same = [i for i in all_items(client) if i["occurred_at"].endswith("08:54:48")]
    assert len(same) == 2
    assert all(i["has_video"] and i["source"] == "csv" for i in same)
    assert {next(m["name"] for m in i["media"] if m["kind"] == "video") for i in same} == {
        "evt1_571afc3e_20261203_085448_e572e871.mp4",
        "evt1_571afc3e_20261203_085522_4cefa518.mp4"}

def test_csv_nested_camera_and_windows_relative_paths(tmp_path):
    source = tmp_path/"output"
    camera = source/"TTD2"
    shutil.copytree(Path(__file__).resolve().parents[1]/"sample_output_csv", camera)
    edit_csv(source, lambda rows: [row.update({
        "Ảnh":row["Ảnh"].replace("/", "\\"),
        "Video":row["Video"].replace("/", "\\")}) for row in rows])
    store = Store(source, tmp_path/"db.sqlite3")
    assert store.scan() and not store.errors
    with connect(store.database) as db:
        events = [dict(r) for r in db.execute("SELECT * FROM events")]
    assert len(events) == 5 and all(i["camera"] == "TTD2" for i in events)
    assert sum(all((source/m["path"]).is_file() for m in json.loads(i["media_json"])) for i in events) == 4

def test_csv_ok_not_applicable_review_is_valid(tmp_path):
    app, client, token = make_csv_app(tmp_path)
    i = next(i for i in all_items(client) if i["process_status"] == "OK")
    r = client.patch("/api/events/"+i["id"], json={
        "status":"Không áp dụng", "note":"Chu trình hoàn tất", "version":i["updated_at"]},
        headers={"X-CSRF-Token":token})
    assert r.status_code == 200
    assert r.get_json()["process_status"] == "OK"
    assert r.get_json()["status"] == "Không áp dụng"

def test_csv_media_auth_range_and_readonly_source(tmp_path):
    import hashlib
    app, client, token = make_csv_app(tmp_path)
    store = app.extensions["store"]
    before = {p.relative_to(store.output).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
              for p in store.output.rglob("*") if p.is_file()}
    i = next(i for i in all_items(client) if i["has_video"])
    video = next(m for m in i["media"] if m["kind"] == "video")
    response = client.get(video["url"], headers={"Range":"bytes=0-99"})
    assert response.status_code == 206 and len(response.data) == 100
    assert app.test_client().get(video["url"]).status_code == 401
    assert client.post("/api/rescan",headers={"X-CSRF-Token":token}).get_json()["ok"]
    assert client.get("/api/export").status_code == 200
    assert client.patch("/api/events/"+i["id"],json={"status":"Đã xác nhận",
        "note":"Đã kiểm tra", "version":i["updated_at"]},
        headers={"X-CSRF-Token":token}).status_code == 200
    after = {p.relative_to(store.output).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
             for p in store.output.rglob("*") if p.is_file()}
    assert before == after

def test_additive_database_migration_preserves_review(tmp_path):
    app, client, token = make_csv_app(tmp_path)
    store = app.extensions["store"]
    i = all_items(client)[0]
    assert client.patch("/api/events/"+i["id"],json={"status":"Đã xác nhận",
        "note":"Giữ ghi chú", "version":i["updated_at"]},
        headers={"X-CSRF-Token":token}).status_code == 200
    with sqlite3.connect(store.database) as db:
        for column in ("process_status", "reason", "cycle_uuid"):
            db.execute(f"ALTER TABLE events DROP COLUMN {column}")
    migrated = Store(store.output, store.database)
    assert migrated.scan()
    with connect(store.database) as db:
        row = db.execute("SELECT * FROM events WHERE id=?", (i["id"],)).fetchone()
        assert row["note"] == "Giữ ghi chú" and row["review_status"] == "Đã xác nhận"
        assert row["process_status"] == "OK" and row["cycle_uuid"] == i["cycle_uuid"]
        assert db.execute("SELECT COUNT(*) FROM audit").fetchone()[0] == 1

def test_csv_archived_partial_evidence_keeps_original_paths(tmp_path):
    app, client, token = make_csv_app(tmp_path)
    store = app.extensions["store"]
    i = next(i for i in all_items(client) if i["has_video"])
    image = next(m for m in i["media"] if m["kind"] == "image")
    (store.output/image["path"]).unlink()
    next(store.output.glob("*.csv")).unlink()
    assert store.scan()
    assert client.get("/api/events").get_json()["total"] == 5
    after = client.get("/api/events/"+i["id"]).get_json()
    assert after["has_video"] and not after["has_image"] and len(after["media"]) == 2
    assert after["event_uuid"] == i["event_uuid"]

def test_csv_truncated_optional_columns_keeps_cached_data(tmp_path):
    app, client, token = make_csv_app(tmp_path)
    store = app.extensions["store"]
    path = next(store.output.glob("*.csv"))
    header = path.read_text(encoding="utf-8-sig").splitlines()[0]
    path.write_text(header+"\n08:30:51,TTD2,Kiểm tra,NG,Lý do,Chờ xác minh\n", encoding="utf-8-sig")
    assert store.scan() and store.errors
    assert client.get("/api/events").get_json()["total"] == 5
