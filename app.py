"""LAN violation dashboard. Source files are read-only; verification is stored in SQLite."""
import os, re, json, hashlib, sqlite3, threading, time, secrets, logging, csv, copy
from pathlib import Path
from datetime import datetime, date, time as dt_time, timedelta
from collections import defaultdict, Counter
from functools import wraps
from flask import Flask, request, jsonify, render_template, session, redirect, url_for, send_file, abort, g
from werkzeug.security import generate_password_hash, check_password_hash
import openpyxl
from settings import Settings, ensure_source

BASE = Path(__file__).resolve().parent
STATUSES = ["Chờ xác minh", "Đã xác nhận", "Không phải vi phạm", "Không áp dụng"]
MEDIA_RE = re.compile(r"^(?P<prefix>.+)_(?P<stamp>\d{8}_\d{6})_(?P<short>[0-9a-fA-F]{8,32})$")
DATE_RE = re.compile(r"^lich_su_(\d{4}-\d{2}-\d{2})\.(?:xlsx|csv)$", re.I)

def connect(path):
    con = sqlite3.connect(str(path), timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con

class Store:
    def __init__(self, output, database, source_check=None):
        self.output = Path(output).resolve()
        self.database = Path(database)
        self.database.parent.mkdir(parents=True, exist_ok=True)
        self.source_check = source_check
        self.lock = threading.Lock()
        self.cache = {}
        self.last_scan = None
        self.errors = []
        with connect(self.database) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
            CREATE TABLE IF NOT EXISTS events(
                id TEXT PRIMARY KEY, camera TEXT NOT NULL, occurred_at TEXT NOT NULL,
                violation TEXT NOT NULL, source_status TEXT NOT NULL, review_status TEXT,
                note TEXT NOT NULL DEFAULT '', source TEXT NOT NULL, source_file TEXT,
                source_sheet TEXT, source_row INTEGER, event_uuid TEXT,
                media_json TEXT NOT NULL DEFAULT '[]', present INTEGER NOT NULL DEFAULT 1,
                first_seen TEXT NOT NULL, updated_at TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS idx_event_time ON events(occurred_at);
            CREATE TABLE IF NOT EXISTS audit(
                id INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT NOT NULL,
                changed_at TEXT NOT NULL, actor TEXT NOT NULL,
                old_status TEXT, new_status TEXT, old_note TEXT, new_note TEXT);
            """)
            # Additive migration: preserve existing events, reviews and audit history.
            columns = {r["name"] for r in db.execute("PRAGMA table_info(events)")}
            for name in ("process_status", "reason", "cycle_uuid"):
                if name not in columns:
                    db.execute(f"ALTER TABLE events ADD COLUMN {name} TEXT NOT NULL DEFAULT ''")

    def scan(self):
        if not self.lock.acquire(blocking=False):
            return False
        errors = []
        try:
            if self.source_check:
                self.source_check()
            elif not self.output.is_dir():
                raise ValueError("Không truy cập được thư mục nguồn; giữ nguyên lịch sử đã đọc.")
            records = []
            seen_files = set()
            for path in sorted(self.output.rglob("*")):
                if not path.is_file() or path.suffix.lower() not in {".xlsx", ".csv"}:
                    continue
                if not path.resolve().is_relative_to(self.output):
                    continue
                if path.name.startswith("~$"):
                    continue
                match = DATE_RE.match(path.name)
                if not match:
                    continue
                rel = path.relative_to(self.output).as_posix()
                seen_files.add(rel)
                try:
                    stat = path.stat()
                    signature = (stat.st_mtime_ns, stat.st_size)
                    cached = self.cache.get(rel)
                    if cached and cached[0] == signature:
                        records.extend(copy.deepcopy(cached[1]))
                        continue
                    parsed = (self.read_csv(path, match.group(1), rel) if path.suffix.lower() == ".csv"
                              else self.read_excel(path, match.group(1), rel))
                    after = path.stat()
                    if (after.st_mtime_ns, after.st_size) != signature:
                        raise ValueError("File lịch sử đang thay đổi; sẽ đọc lại ở lần quét tiếp theo.")
                    self.cache[rel] = (signature, parsed)
                    records.extend(copy.deepcopy(parsed))
                except Exception as exc:
                    errors.append(f"{rel}: {type(exc).__name__}: {exc}")
                    # Retain last good data while producer is writing the workbook.
                    if rel in self.cache:
                        records.extend(copy.deepcopy(self.cache[rel][1]))
            for removed in set(self.cache) - seen_files:
                del self.cache[removed]

            registry = {}
            rp = self.output / "excel_log_registry.json"
            if rp.exists() and rp.resolve().is_relative_to(self.output):
                try:
                    raw = json.loads(rp.read_text(encoding="utf-8-sig"))
                    if isinstance(raw, dict):
                        registry = raw
                except Exception as exc:
                    errors.append(f"excel_log_registry.json: {exc}")

            claimed = set()
            cameras_by_time = defaultdict(set)
            for rec in records:
                cameras_by_time[rec["occurred_at"]].add(rec["camera"])
                rec["media"] = [self.media_info(m["path"]) for m in rec.get("media", [])]
                claimed.update(m["path"] for m in rec["media"])
            with connect(self.database) as old_db:
                historical_rows = [dict(r) for r in old_db.execute(
                    "SELECT * FROM events WHERE source IN ('excel','excel_archived','csv','csv_archived')")]
            historical_by_path = defaultdict(list)
            for old in historical_rows:
                if old["source_file"] not in seen_files:
                    for m in json.loads(old["media_json"]):
                        historical_by_path[m["path"]].append(old)

            groups = {}
            for path in sorted(self.output.rglob("*")):
                if not path.is_file() or path.suffix.lower() not in {".mp4", ".jpg", ".jpeg", ".png", ".webm"}:
                    continue
                # Resolve paths now; do not follow symlinks outside the configured folder.
                if not path.resolve().is_relative_to(self.output):
                    continue
                match = MEDIA_RE.match(path.stem)
                if not match:
                    continue
                try:
                    moment = datetime.strptime(match["stamp"], "%Y%m%d_%H%M%S").isoformat()
                except ValueError:
                    continue
                relative = path.relative_to(self.output).as_posix()
                if relative in claimed:
                    continue
                parts = path.relative_to(self.output).parts
                # Flat output/YYYY-MM/DD is not a camera folder.
                if re.fullmatch(r"\d{4}-\d{2}", parts[0]) or len(parts) == 1:
                    cameras = cameras_by_time.get(moment, set())
                    old_matches = historical_by_path.get(relative, [])
                    camera = (next(iter(cameras)) if len(cameras) == 1 else
                              old_matches[0]["camera"] if len(old_matches) == 1 else "Không rõ camera")
                else:
                    camera = parts[0]
                group_key = (camera, moment, path.parent.relative_to(self.output).as_posix(), path.stem)
                g = groups.setdefault(group_key, dict(camera=camera, occurred_at=moment,
                    stem=path.stem, short=match["short"].lower(), files=[]))
                stat = path.stat()
                g["files"].append(dict(path=path.relative_to(self.output).as_posix(),
                    name=path.name, kind="video" if path.suffix.lower() in {".mp4", ".webm"} else "image",
                    bytes=stat.st_size, modified_at=datetime.fromtimestamp(stat.st_mtime).isoformat()))

            by_stamp = defaultdict(list)
            for rec in records:
                rec.setdefault("media", [])
                rec.setdefault("event_uuid", None)
                by_stamp[(rec["camera"], rec["occurred_at"])].append(rec)
            media_by_stamp = defaultdict(list)
            for g in groups.values():
                media_by_stamp[(g["camera"], g["occurred_at"])].append(g)
            for key, bundles in media_by_stamp.items():
                candidates = by_stamp.get(key, [])
                # Reuse a historical Excel event if its workbook disappeared, rather than
                # creating a duplicate media-only event for the same attached bundle.
                if not candidates and len(bundles) == 1:
                    with connect(self.database) as old_db:
                        old_rows = old_db.execute(
                            "SELECT * FROM events WHERE camera=? AND occurred_at=? "
                            "AND source IN ('excel','excel_archived','csv','csv_archived')", key).fetchall()
                    historical = [r for r in old_rows if r["source_file"] not in seen_files]
                    if len(historical) == 1:
                        old = dict(historical[0])
                        expected = {m["path"] for m in json.loads(old["media_json"])}
                        found = {m["path"] for m in bundles[0]["files"]}
                        if expected and (expected == found or
                                         (old["source"].startswith("csv") and found <= expected)):
                            archived_csv = old["source"].startswith("csv")
                            old.update(source="csv_archived" if archived_csv else "excel_archived",
                                       present=0,
                                       media=[self.media_info(m["path"]) for m in json.loads(old["media_json"])]
                                             if archived_csv else [],
                                       event_uuid=old["event_uuid"])
                            records.append(old)
                            candidates = [old]
                # No nearest-time guessing and no arbitrary assignment of duplicate timestamps.
                for g in bundles:
                    uuids = [uid for uid, meta in registry.items()
                             if isinstance(uid, str) and isinstance(meta, dict) and uid.lower().startswith(g["short"])
                             and meta.get("camera") == g["camera"]
                             and meta.get("day") == g["occurred_at"][:10]]
                    uid = uuids[0] if len(uuids) == 1 else None
                    if len(candidates) == 1 and len(bundles) == 1 and (
                            not candidates[0]["media"] or
                            (candidates[0]["source"] == "csv_archived" and
                             {m["path"] for m in g["files"]} <=
                             {m["path"] for m in candidates[0]["media"]})):
                        if not candidates[0]["media"]:
                            candidates[0]["media"] = g["files"]
                        candidates[0]["event_uuid"] = candidates[0].get("event_uuid") or uid
                    else:
                        records.append(dict(id=self.key("media", g["camera"], g["occurred_at"], g["stem"]),
                            camera=g["camera"], occurred_at=g["occurred_at"],
                            violation="Chưa có dữ liệu lịch sử", source_status="Chờ xác minh",
                            source="media_ambiguous" if candidates else "media",
                            source_file=None, source_sheet=None, source_row=None,
                            event_uuid=uid, media=g["files"]))
            now = datetime.now().isoformat(timespec="seconds")
            with connect(self.database) as db:
                db.execute("UPDATE events SET present=0")
                for rec in records:
                    db.execute("""INSERT INTO events
                        (id,camera,occurred_at,violation,source_status,source,source_file,source_sheet,
                         source_row,event_uuid,media_json,present,first_seen,updated_at,process_status,reason,cycle_uuid)
                         VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                         ON CONFLICT(id) DO UPDATE SET camera=excluded.camera,
                         occurred_at=excluded.occurred_at,violation=excluded.violation,
                         source_status=excluded.source_status,source=excluded.source,
                         source_file=excluded.source_file,source_sheet=excluded.source_sheet,
                         source_row=excluded.source_row,event_uuid=excluded.event_uuid,
                         process_status=excluded.process_status,reason=excluded.reason,cycle_uuid=excluded.cycle_uuid,
                         updated_at=CASE WHEN events.source_status<>excluded.source_status
                         OR events.media_json<>excluded.media_json
                         OR events.violation<>excluded.violation
                         OR events.process_status<>excluded.process_status
                         OR events.reason<>excluded.reason OR events.cycle_uuid<>excluded.cycle_uuid
                         THEN excluded.updated_at ELSE events.updated_at END,
                         media_json=excluded.media_json,present=excluded.present""",
                        (rec["id"],rec["camera"],rec["occurred_at"],rec["violation"],rec["source_status"],
                         rec["source"],rec["source_file"],rec["source_sheet"],rec["source_row"],
                         rec["event_uuid"],json.dumps(rec["media"],ensure_ascii=False),rec.get("present",1),now,now,
                         rec.get("process_status",""),rec.get("reason",""),rec.get("cycle_uuid","")))
            self.last_scan = now
            self.errors = errors[:30]
            return True
        except Exception as exc:
            logging.exception("Scan failed")
            self.errors = errors + [f"Scan: {type(exc).__name__}: {exc}"]
            return False
        finally:
            self.lock.release()

    @staticmethod
    def key(*values):
        return hashlib.sha256("\x1f".join(map(str, values)).encode()).hexdigest()[:32]

    def media_info(self, relative):
        path = (self.output / relative).resolve()
        if not path.is_relative_to(self.output):
            raise ValueError("Đường dẫn media nằm ngoài thư mục nguồn.")
        suffix = path.suffix.lower()
        if suffix not in {".jpg", ".jpeg", ".png", ".mp4", ".webm"}:
            raise ValueError(f"Định dạng media không được hỗ trợ: {relative}")
        stat = path.stat() if path.is_file() else None
        return dict(path=relative, name=Path(relative).name,
                    kind="video" if suffix in {".mp4", ".webm"} else "image",
                    bytes=stat.st_size if stat else 0,
                    modified_at=datetime.fromtimestamp(stat.st_mtime).isoformat() if stat else None)

    def csv_media_path(self, raw, csv_path):
        text = str(raw or "").strip().replace("\\", "/")
        if not text:
            return None
        # CSV paths are relative to the containing log folder, with root-relative
        # fallback for logs nested under CAMERA/. Never allow absolute/traversal paths.
        if text.startswith("/") or re.match(r"^[A-Za-z]:", text) or ".." in text.split("/"):
            raise ValueError(f"Đường dẫn media không an toàn: {text}")
        local = (csv_path.parent / text).resolve()
        root = (self.output / text).resolve()
        for candidate in (local, root):
            if not candidate.is_relative_to(self.output):
                raise ValueError("Đường dẫn media nằm ngoài thư mục nguồn.")
        chosen = local if local.is_file() or not root.is_file() else root
        return chosen.relative_to(self.output).as_posix()

    def read_csv(self, path, day, rel):
        date.fromisoformat(day)
        result, counts, uuids = [], Counter(), set()
        needed = ["Thời gian", "Camera", "Loại vi phạm", "Trạng thái xác minh"]
        with path.open("r", encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream, strict=True)
            if not reader.fieldnames:
                raise ValueError("CSV chưa có tiêu đề.")
            reader.fieldnames = [h.strip() for h in reader.fieldnames]
            if len(set(reader.fieldnames)) != len(reader.fieldnames) or not all(h in reader.fieldnames for h in needed):
                raise ValueError("CSV thiếu cột lịch sử hoặc có tiêu đề trùng.")
            for num, row in enumerate(reader, 2):
                if not any(str(v or "").strip() for v in row.values()):
                    continue
                if None in row or any(row.get(h) is None for h in reader.fieldnames):
                    raise ValueError(f"Dòng {num}: số cột CSV không hợp lệ.")
                def value(name):
                    return str(row.get(name) or "").strip()
                try:
                    text = value("Thời gian")
                    try:
                        clock = datetime.strptime(text, "%H:%M:%S").strftime("%H:%M:%S")
                    except ValueError:
                        clock = datetime.strptime(text, "%H:%M").strftime("%H:%M:%S")
                    camera = value("Camera") or (path.parent.name if path.parent != self.output else "Không rõ camera")
                    violation = value("Loại vi phạm") or "Không rõ"
                    stamp = f"{day}T{clock}"
                    uid = value("Mã sự kiện")
                    bucket = (camera, stamp, violation)
                    counts[bucket] += 1
                    if uid:
                        identity = (camera, uid)
                        if identity in uuids:
                            raise ValueError("Mã sự kiện trùng trong cùng camera.")
                        uuids.add(identity)
                    media = []
                    for column in ("Ảnh", "Video"):
                        relative = self.csv_media_path(value(column), path)
                        if relative and relative not in {m["path"] for m in media}:
                            media.append(self.media_info(relative))
                    result.append(dict(
                        id=self.key("csv_uuid", camera, uid) if uid else
                           self.key("csv", rel, *bucket, counts[bucket]),
                        camera=camera, occurred_at=stamp, violation=violation,
                        source_status=value("Trạng thái xác minh") or
                                      ("Không áp dụng" if value("Trạng thái") == "OK" else "Chờ xác minh"),
                        process_status=value("Trạng thái"), reason=value("Nguyên nhân"),
                        cycle_uuid=value("Mã chu trình"), event_uuid=uid or None,
                        source="csv", source_file=rel, source_sheet=None, source_row=num, media=media))
                except (ValueError, OSError) as exc:
                    raise ValueError(f"Dòng {num}: {exc}") from exc
        return result

    def read_excel(self, path, day, rel):
        date.fromisoformat(day)
        book = openpyxl.load_workbook(path, read_only=True, data_only=True)
        result, counts = [], Counter()
        try:
            for sheet in book.worksheets:
                rows = sheet.iter_rows(values_only=True)
                header = next(rows, ())
                mapping = {str(v).strip(): i for i, v in enumerate(header) if v is not None}
                needed = ["Thời gian", "Camera", "Loại vi phạm", "Trạng thái xác minh"]
                if not all(h in mapping for h in needed):
                    continue
                for num, row in enumerate(rows, 2):
                    vals = [row[mapping[h]] if mapping[h] < len(row) else None for h in needed]
                    if all(v is None for v in vals):
                        continue
                    raw, camera, violation, status = vals
                    if isinstance(raw, datetime):
                        clock = raw.time().replace(microsecond=0).isoformat()
                    elif isinstance(raw, dt_time):
                        clock = raw.replace(microsecond=0).isoformat()
                    elif isinstance(raw, (int, float)) and not isinstance(raw, bool) and 0 <= raw < 1:
                        clock = (datetime(2000, 1, 1) + timedelta(seconds=round(raw*86400))).strftime("%H:%M:%S")
                    else:
                        text = str(raw).strip()
                        try:
                            clock = datetime.strptime(text, "%H:%M:%S").strftime("%H:%M:%S")
                        except ValueError:
                            clock = datetime.strptime(text, "%H:%M").strftime("%H:%M:%S")
                    camera = str(camera or path.parent.name).strip()
                    violation = str(violation or "Không rõ").strip()
                    stamp = f"{day}T{clock}"
                    bucket = (camera, stamp, violation)
                    counts[bucket] += 1
                    result.append(dict(id=self.key("excel",rel,sheet.title,*bucket,counts[bucket]),
                        camera=camera,occurred_at=stamp,violation=violation,
                        source_status=str(status or "Chờ xác minh").strip(),source="excel",
                        source_file=rel,source_sheet=sheet.title,source_row=num))
            if not result:
                # An empty workbook with valid headers is valid; unknown headers are not.
                if not any(all(h in {str(c.value).strip() for c in next(s.iter_rows(), ())}
                               for h in ["Thời gian","Camera","Loại vi phạm","Trạng thái xác minh"])
                           for s in book.worksheets):
                    raise ValueError("Không tìm thấy 4 cột lịch sử được hỗ trợ.")
            return result
        finally:
            book.close()

def serialize(row, output):
    item = dict(row)
    media = json.loads(item.pop("media_json"))
    for m in media:
        p = (output / m["path"]).resolve()
        m["available"] = p.is_relative_to(output) and p.is_file()
        m["url"] = url_for("media_file", event_id=item["id"], relative=m["path"])
    item["media"] = media
    item["status"] = item["review_status"] or item["source_status"]
    item["has_video"] = any(m["kind"] == "video" and m["available"] for m in media)
    item["has_image"] = any(m["kind"] == "image" and m["available"] for m in media)
    return item

def create_app(output=None, database=None, password=None, start_scanner=True):
    app = Flask(__name__)
    app.config.update(MAX_CONTENT_LENGTH=32768, SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax", PERMANENT_SESSION_LIFETIME=timedelta(hours=12))
    data = Path(os.getenv("DASHBOARD_DATA_DIR", str(Path(database).parent if database else BASE / "data")))
    data.mkdir(parents=True, exist_ok=True)
    secret_path = data / ".session_key"
    if not os.getenv("DASHBOARD_SECRET"):
        # Exclusive creation makes simultaneous starts safe.
        try:
            with open(secret_path, "x", encoding="utf-8") as f:
                f.write(secrets.token_hex(32))
            try: secret_path.chmod(0o600)
            except OSError: pass
        except FileExistsError:
            pass
    app.secret_key = os.getenv("DASHBOARD_SECRET") or secret_path.read_text().strip()
    settings = Settings(data, app.secret_key, output, password, database)
    source_lock = threading.RLock()

    def make_store(value):
        source = value["output_dir"]
        key = Settings.source_key(source)
        db_path = value["source_databases"][key]
        def check():
            ensure_source(source, value["network_username"], settings.password(value))
        return Store(source, db_path, source_check=check)

    store = make_store(settings.value)
    app.extensions["store"] = store
    app.extensions["settings"] = settings
    store.scan()

    @app.before_request
    def lock_source():
        # Keep a request on one consistent source while settings/scanner may change it.
        source_lock.acquire()
        g.source_locked = True

    @app.teardown_request
    def unlock_source(exc):
        if getattr(g, "source_locked", False):
            g.source_locked = False
            source_lock.release()

    attempts, attempts_lock = {}, threading.Lock()

    def login_required(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            if not session.get("logged_in") or session.get("auth_version") != settings.value["auth_version"]:
                if request.path.startswith("/api/") or request.path.startswith("/media/"):
                    return jsonify(error="Cần đăng nhập"), 401
                return redirect(url_for("login"))
            return fn(*args, **kwargs)
        return wrapped

    def csrf_check():
        token = request.headers.get("X-CSRF-Token") or request.form.get("csrf")
        expected = session.get("csrf")
        if not token or not expected or not secrets.compare_digest(token, expected):
            abort(403, description="CSRF token không hợp lệ")

    @app.after_request
    def headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "img-src 'self' data:; media-src 'self'; connect-src 'self'; "
            "frame-ancestors 'none'; base-uri 'self'; form-action 'self'")
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.route("/login", methods=["GET", "POST"])
    def login():
        session.setdefault("csrf", secrets.token_hex(24))
        error = None
        if request.method == "POST":
            csrf_check()
            ip = request.remote_addr or "unknown"
            now = time.monotonic()
            with attempts_lock:
                # Evict expired entries, cap memory, and don't trust forwarded headers.
                for key in list(attempts):
                    attempts[key] = [t for t in attempts[key] if now-t < 300]
                    if not attempts[key]: del attempts[key]
                recent = attempts.get(ip, [])
                if len(recent) >= 10:
                    return render_template("login.html",error="Thử quá nhiều lần. Chờ 5 phút."), 429
                if len(attempts) > 10000:
                    attempts.clear()
                attempts.setdefault(ip, []).append(now)
            if check_password_hash(settings.value["password_hash"], request.form.get("password", "")):
                with attempts_lock: attempts.pop(ip, None)
                session.clear()
                session.update(logged_in=True, csrf=secrets.token_hex(24),
                               auth_version=settings.value["auth_version"])
                session.permanent = True
                return redirect(url_for("index"))
            error = "Mật khẩu không đúng."
        return render_template("login.html", error=error)

    @app.post("/logout")
    @login_required
    def logout():
        csrf_check()
        session.clear()
        return redirect(url_for("login"))

    @app.get("/")
    @login_required
    def index():
        return render_template("index.html", statuses=STATUSES)

    @app.route("/api/settings", methods=["GET", "POST"])
    @login_required
    def dashboard_settings():
        nonlocal store
        if request.method == "GET":
            return jsonify(settings.public())
        csrf_check()
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify(error="Dữ liệu cấu hình không hợp lệ."), 400
        current = body.get("current_password", "")
        if not isinstance(current, str) or not check_password_hash(settings.value["password_hash"], current):
            return jsonify(error="Mật khẩu dashboard hiện tại không đúng."), 403
        value = dict(settings.value)
        value["source_databases"] = dict(value["source_databases"])
        source = body.get("output_dir", value["output_dir"])
        username = body.get("network_username", value["network_username"])
        network_password = body.get("network_password", "")
        new_password = body.get("new_password", "")
        if not all(isinstance(v, str) for v in [source, username, network_password, new_password]):
            return jsonify(error="Các trường cấu hình phải là chuỗi."), 400
        source, username = source.strip(), username.strip()
        if not source or len(source) > 2048 or len(username) > 256 or len(network_password) > 1024:
            return jsonify(error="Đường dẫn hoặc thông tin mạng không hợp lệ."), 400
        if new_password and not 4 <= len(new_password) <= 256:
            return jsonify(error="Mật khẩu dashboard mới phải có 4–256 ký tự; nên dùng ít nhất 12 ký tự."), 400
        value["output_dir"], value["network_username"] = source, username
        if body.get("clear_network_password") is True:
            value["network_password"] = settings.encrypt("")
        elif network_password:
            value["network_password"] = settings.encrypt(network_password)
        source_changed = Settings.source_key(source) != Settings.source_key(settings.value["output_dir"])
        credentials_changed = (username != settings.value["network_username"] or
                               value["network_password"] != settings.value["network_password"])
        # Password-only changes remain possible even if the share is offline.
        if source_changed or credentials_changed:
            try:
                ensure_source(source, username, settings.password(value), force=True)
            except (OSError, ValueError) as exc:
                return jsonify(error=str(exc)), 400
        if new_password:
            value["password_hash"] = generate_password_hash(new_password)
            value["auth_version"] += 1
        if source_changed:
            key = Settings.source_key(source)
            value["source_databases"].setdefault(key, str(data / ("source_" + Store.key(key) + ".sqlite3")))
        try:
            replacement = make_store(value) if source_changed else store
            settings.save(value)
        except (OSError, sqlite3.Error) as exc:
            logging.exception("Cannot save settings")
            return jsonify(error="Không lưu được cấu hình. Kiểm tra quyền ghi thư mục data."), 500
        store = replacement
        # Refresh the source check with newly stored credentials even on the same path.
        active = dict(value)
        store.source_check = lambda: ensure_source(active["output_dir"], active["network_username"],
                                                    settings.password(active))
        app.extensions["store"] = store
        session["auth_version"] = value["auth_version"]
        ok = store.scan()
        return jsonify(ok=True, scan_ok=ok, errors=store.errors, **settings.public())

    def filters():
        clauses, params = [], []
        for arg, column in [("camera","camera"),("violation","violation"),("result","process_status")]:
            v = request.args.get(arg)
            if v:
                clauses.append(f"{column}=?"); params.append(v)
        status = request.args.get("status")
        if status:
            clauses.append("COALESCE(review_status,source_status)=?"); params.append(status)
        for arg, operator in [("from",">="),("to","<=")]:
            v = request.args.get(arg)
            if v:
                try: date.fromisoformat(v)
                except ValueError: abort(400, description="Ngày không hợp lệ")
                clauses.append(f"substr(occurred_at,1,10){operator}?"); params.append(v)
        q = request.args.get("q", "").strip()[:200]
        if q:
            clauses.append("(camera LIKE ? OR violation LIKE ? OR note LIKE ? OR event_uuid LIKE ? OR reason LIKE ? OR cycle_uuid LIKE ?)")
            params.extend([f"%{q}%"]*6)
        if request.args.get("present") == "1": clauses.append("present=1")
        return (" WHERE "+" AND ".join(clauses) if clauses else ""), params

    @app.get("/api/events")
    @login_required
    def events():
        where, params = filters()
        try:
            page = max(1, int(request.args.get("page", 1)))
            limit = min(100, max(1, int(request.args.get("limit", 25))))
        except ValueError: abort(400)
        with connect(store.database) as db:
            total = db.execute("SELECT COUNT(*) FROM events"+where, params).fetchone()[0]
            rows = db.execute("SELECT * FROM events"+where+" ORDER BY occurred_at DESC,id LIMIT ? OFFSET ?",
                              params+[limit, (page-1)*limit]).fetchall()
        items = [serialize(r, store.output) for r in rows]
        return jsonify(items=items, total=total, page=page, limit=limit)

    @app.get("/api/stats")
    @login_required
    def stats():
        where, params = filters()
        with connect(store.database) as db:
            rows = db.execute("SELECT * FROM events"+where, params).fetchall()
            cameras = [r[0] for r in db.execute("SELECT DISTINCT camera FROM events ORDER BY camera")]
            violations = [r[0] for r in db.execute("SELECT DISTINCT violation FROM events ORDER BY violation")]
            statuses = [r[0] for r in db.execute("SELECT DISTINCT COALESCE(review_status,source_status) FROM events")]
        items = [serialize(r, store.output) for r in rows]
        by_status = Counter(i["status"] for i in items)
        daily = Counter(i["occurred_at"][:10] for i in items)
        by_camera = Counter(i["camera"] for i in items)
        return jsonify(total=len(items), with_video=sum(i["has_video"] for i in items),
            without_video=sum(not i["has_video"] for i in items),
            pending=by_status["Chờ xác minh"], ok=sum(i["process_status"]=="OK" for i in items),
            ng=sum(i["process_status"]=="NG" for i in items),
            by_result=Counter(i["process_status"] or "Không rõ" for i in items),
            by_status=by_status, by_camera=by_camera,
            daily=[dict(day=k,count=v) for k,v in sorted(daily.items())],
            cameras=cameras, violations=violations, statuses=sorted(set(STATUSES+statuses)),
            last_scan=store.last_scan, errors=store.errors, output_dir=settings.value["output_dir"],
            scan_seconds=app.config["SCAN_SECONDS"])

    @app.route("/api/events/<event_id>", methods=["GET", "PATCH"])
    @login_required
    def detail(event_id):
        with connect(store.database) as db:
            if request.method == "PATCH":
                csrf_check()
                body = request.get_json(silent=True) or {}
                status, note = body.get("status"), body.get("note", "")
                if status not in STATUSES or not isinstance(note, str) or len(note)>5000:
                    return jsonify(error="Trạng thái/ghi chú không hợp lệ (tối đa 5.000 ký tự)."),400
                db.execute("BEGIN IMMEDIATE")
                row = db.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
                if row is None: abort(404)
                if body.get("version") != row["updated_at"]:
                    return jsonify(error="Dữ liệu đã thay đổi. Tải lại chi tiết trước khi lưu."),409
                now = datetime.now().isoformat(timespec="microseconds")
                db.execute("UPDATE events SET review_status=?,note=?,updated_at=? WHERE id=?",
                           (status,note,now,event_id))
                db.execute("""INSERT INTO audit(event_id,changed_at,actor,old_status,new_status,old_note,new_note)
                             VALUES(?,?,?,?,?,?,?)""", (event_id,now,"Tài khoản nội bộ",
                             row["review_status"] or row["source_status"],status,row["note"],note))
            row = db.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
            if row is None: abort(404)
            history = [dict(r) for r in db.execute(
                "SELECT * FROM audit WHERE event_id=? ORDER BY id DESC", (event_id,))]
        item = serialize(row,store.output)
        item["audit"] = history
        return jsonify(item)

    @app.post("/api/rescan")
    @login_required
    def rescan():
        csrf_check()
        ok = store.scan()
        return jsonify(ok=ok, last_scan=store.last_scan, errors=store.errors)

    @app.get("/media/<event_id>/<path:relative>")
    @login_required
    def media_file(event_id, relative):
        with connect(store.database) as db:
            row = db.execute("SELECT media_json FROM events WHERE id=?", (event_id,)).fetchone()
        if row is None: abort(404)
        allowed = {m["path"] for m in json.loads(row[0])}
        if relative not in allowed: abort(404)
        file = (store.output / relative).resolve()
        if not file.is_relative_to(store.output) or not file.is_file(): abort(404)
        # Flask/Werkzeug implements byte ranges for HTML5 seeking.
        return send_file(file, conditional=True, as_attachment=request.args.get("download")=="1")


    preview_cache = data / "video_cache"
    preview_cache.mkdir(exist_ok=True)
    preview_jobs, preview_lock = {}, threading.Lock()
    preview_slot = threading.Semaphore(1)

    def preview_info(event_id, relative):
        with connect(store.database) as db:
            row = db.execute("SELECT media_json FROM events WHERE id=?", (event_id,)).fetchone()
        if row is None: abort(404)
        media = [m for m in json.loads(row[0]) if m["path"]==relative and m["kind"]=="video"]
        if len(media)!=1: abort(404)
        original = (store.output / relative).resolve()
        if not original.is_relative_to(store.output) or not original.is_file(): abort(404)
        st = original.stat()
        key = Store.key(str(store.output), event_id, relative, st.st_size, st.st_mtime_ns)
        return original, key, preview_cache / (key+".mp4")

    @app.route("/api/events/<event_id>/preview", methods=["GET","POST"])
    @login_required
    def prepare_preview(event_id):
        import shutil, subprocess
        relative = request.args.get("relative","")
        original, key, cached = preview_info(event_id, relative)
        if cached.is_file():
            return jsonify(state="ready", url=url_for("preview_file",event_id=event_id,relative=relative))
        with preview_lock:
            state = dict(preview_jobs.get(key, {"state":"not_started"}))
        if request.method == "GET": return jsonify(state)
        csrf_check()
        ffmpeg = shutil.which(os.getenv("FFMPEG_BIN","ffmpeg"))
        if not ffmpeg:
            return jsonify(error="Máy chủ chưa có FFmpeg trong PATH. Cài FFmpeg rồi khởi động lại dashboard."),400
        with preview_lock:
            if preview_jobs.get(key,{}).get("state") in {"queued","processing"}:
                return jsonify(preview_jobs[key])
            if sum(j.get("state") in {"queued","processing"} for j in preview_jobs.values())>=20:
                return jsonify(error="Hàng đợi video đang đầy. Vui lòng thử lại sau."),429
            # Bound in-memory state. Completed files remain in the disk cache.
            if len(preview_jobs)>1000:
                for k in list(preview_jobs):
                    if preview_jobs[k].get("state") not in {"queued","processing"}:
                        del preview_jobs[k]
            preview_jobs[key] = {"state":"queued"}
        def convert():
            temporary = preview_cache / (key+".tmp.mp4")
            try:
                with preview_slot:
                    with preview_lock: preview_jobs[key]={"state":"processing"}
                    result = subprocess.run([ffmpeg,"-nostdin","-y","-v","error",
                        "-protocol_whitelist","file,pipe","-i",str(original),
                        "-map","0:v:0","-map","0:a?","-c:v","libx264","-preset","veryfast",
                        "-crf","23","-pix_fmt","yuv420p","-c:a","aac","-movflags","+faststart",
                        str(temporary)],capture_output=True,text=True,timeout=600)
                    if result.returncode:
                        raise RuntimeError(result.stderr[-1500:] or "FFmpeg trả về lỗi.")
                    temporary.replace(cached)
                with preview_lock: preview_jobs[key]={"state":"ready",
                    "url":"/preview/"+event_id+"/"+relative}
            except Exception as exc:
                temporary.unlink(missing_ok=True)
                with preview_lock: preview_jobs[key]={"state":"error","error":str(exc)}
        threading.Thread(target=convert,daemon=True,name="video-converter").start()
        return jsonify(state="queued"),202

    @app.get("/preview/<event_id>/<path:relative>")
    @login_required
    def preview_file(event_id, relative):
        original, key, cached = preview_info(event_id, relative)
        if not cached.is_file(): abort(404)
        return send_file(cached,conditional=True,mimetype="video/mp4")

    @app.get("/api/export")
    @login_required
    def export():
        import io
        # Only exporting an XLSX; source workbooks are never modified.
        # xlsxwriter is used for all new workbooks.
        import xlsxwriter
        where, params = filters()
        with connect(store.database) as db:
            rows = db.execute("SELECT * FROM events"+where+" ORDER BY occurred_at DESC",params).fetchall()
        stream = io.BytesIO()
        book = xlsxwriter.Workbook(stream, {"in_memory":True,"strings_to_formulas":False,"strings_to_urls":False})
        sheet = book.add_worksheet("LichSuViPham")
        fmt = book.add_format({"bold":True,"bg_color":"#DBEAFE"})
        cols = ["Mã dashboard","Thời gian","Camera","Loại vi phạm","Trạng thái nguồn",
                "Trạng thái xác minh","Ghi chú","Có video","Có ảnh","Nguồn còn tồn tại",
                "File nguồn","Sheet","Dòng","Mã sự kiện","Media","Trạng thái (OK/NG)","Nguyên nhân","Mã chu trình"]
        sheet.write_row(0,0,cols,fmt)
        for index, row in enumerate(rows,1):
            i = serialize(row,store.output)
            sheet.write_row(index,0,[i["id"],i["occurred_at"],i["camera"],i["violation"],
                i["source_status"],i["status"],i["note"],"Có" if i["has_video"] else "Không",
                "Có" if i["has_image"] else "Không","Có" if i["present"] else "Không",
                i["source_file"] or "",i["source_sheet"] or "",i["source_row"] or "",
                i["event_uuid"] or "", "\n".join(m["path"] for m in i["media"]),
                i["process_status"],i["reason"],i["cycle_uuid"]])
        sheet.freeze_panes(1,0); sheet.autofilter(0,0,len(rows),len(cols)-1)
        sheet.set_column(0,0,34); sheet.set_column(1,1,22); sheet.set_column(2,5,24)
        sheet.set_column(6,6,45); sheet.set_column(7,15,28)
        sheet.set_column(16,16,80,book.add_format({"text_wrap":True}))
        sheet.set_column(17,17,36)
        book.close(); stream.seek(0)
        return send_file(stream,as_attachment=True,download_name="lich_su_vi_pham.xlsx",
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(413)
    def error_handler(exc):
        if request.path.startswith("/api/"):
            return jsonify(error=exc.description), exc.code
        return str(exc.description), exc.code

    try: app.config["SCAN_SECONDS"] = max(2, int(os.getenv("SCAN_SECONDS","5")))
    except ValueError: app.config["SCAN_SECONDS"] = 5
    if start_scanner:
        stop = threading.Event()
        app.extensions["scanner_stop"] = stop
        def watch():
            while not stop.wait(app.config["SCAN_SECONDS"]):
                with source_lock:
                    store.scan()
        threading.Thread(target=watch,daemon=True,name="output-scanner").start()
    return app

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s")
    from waitress import serve
    app = create_app()
    host = os.getenv("HOST","0.0.0.0")
    port = int(os.getenv("PORT","8989"))
    print(f"Mở http://localhost:{port} hoặc http://<IP-máy-chủ>:{port}", flush=True)
    serve(app,host=host,port=port,threads=8)
