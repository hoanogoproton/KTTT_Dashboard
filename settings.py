"""Persistent dashboard settings and Windows SMB connections."""
import base64
import hashlib
import json
import os
from pathlib import Path
from cryptography.fernet import Fernet
from werkzeug.security import generate_password_hash
import sqlite3

DEFAULT_OUTPUT = r"\\172.17.108.135\pe\ttd3"

class Settings:
    def __init__(self, data, secret, output=None, password=None, database=None):
        self.path = Path(data) / "settings.sqlite3"
        self.cipher = Fernet(base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest()))
        with sqlite3.connect(self.path) as db:
            db.execute("CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY CHECK(id=1), value TEXT NOT NULL)")
            row = db.execute("SELECT value FROM settings WHERE id=1").fetchone()
            if row:
                self.value = json.loads(row[0])
            else:
                source = str(output or os.getenv("OUTPUT_DIR") or DEFAULT_OUTPUT)
                initial_db = str(database or Path(data) / "dashboard.sqlite3")
                self.value = {
                    "output_dir": source,
                    "network_username": os.getenv("NETWORK_USERNAME", ""),
                    "network_password": self.encrypt(os.getenv("NETWORK_PASSWORD", "Pe2011")),
                    "password_hash": generate_password_hash(password or os.getenv("DASHBOARD_PASSWORD") or "1234"),
                    "auth_version": 1,
                    "source_databases": {self.source_key(source): initial_db},
                }
                db.execute("INSERT INTO settings VALUES(1,?)", (json.dumps(self.value),))
        try:
            self.path.chmod(0o600)
        except OSError:
            pass

    @staticmethod
    def source_key(path):
        if path.startswith("\\\\"):
            return path.rstrip("\\/").replace("/", "\\").casefold()
        return os.path.normcase(str(Path(path).resolve()))

    def encrypt(self, password):
        return self.cipher.encrypt(password.encode()).decode()

    def password(self, value=None):
        return self.cipher.decrypt((value or self.value)["network_password"].encode()).decode()

    def save(self, value):
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE settings SET value=? WHERE id=1", (json.dumps(value),))
        self.value = value

    def public(self):
        return dict(output_dir=self.value["output_dir"],
                    network_username=self.value["network_username"],
                    network_password_set=bool(self.password()),
                    network_supported=os.name == "nt")

def ensure_source(path, username="", password="", force=False):
    """Do not create or write to the source, and never shell out with credentials."""
    path = str(path)
    if path.startswith("\\\\"):
        parts = path.strip("\\").split("\\")
        if len(parts) < 2 or not parts[0] or not parts[1]:
            raise ValueError("Đường dẫn UNC phải có dạng \\\\máy-chủ\\chia-sẻ\\thư-mục.")
        if os.name != "nt":
            raise ValueError("Đường dẫn UNC chỉ được kết nối trực tiếp trên Windows. "
                             "Trên Linux/Docker, quản trị viên cần mount SMB rồi chọn đường dẫn mount.")
        if force or not Path(path).is_dir():
            import ctypes
            from ctypes import wintypes
            class NETRESOURCE(ctypes.Structure):
                _fields_ = [("dwScope", wintypes.DWORD), ("dwType", wintypes.DWORD),
                            ("dwDisplayType", wintypes.DWORD), ("dwUsage", wintypes.DWORD),
                            ("lpLocalName", wintypes.LPWSTR), ("lpRemoteName", wintypes.LPWSTR),
                            ("lpComment", wintypes.LPWSTR), ("lpProvider", wintypes.LPWSTR)]
            resource = NETRESOURCE()
            resource.dwType = 1  # RESOURCETYPE_DISK; no drive letter.
            resource.lpRemoteName = "\\\\" + parts[0] + "\\" + parts[1]
            api = ctypes.WinDLL("mpr", use_last_error=True).WNetAddConnection2W
            api.argtypes = [ctypes.POINTER(NETRESOURCE), wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
            api.restype = wintypes.DWORD
            code = api(ctypes.byref(resource), password or None, username or None, 0)
            if code:
                if code == 1219:
                    raise ValueError("Windows đang kết nối máy chủ này bằng tài khoản khác (1219). "
                                     "Ngắt kết nối cũ trên máy chạy dashboard rồi thử lại; ứng dụng không tự ngắt ổ khác.")
                raise ValueError(f"Không kết nối được chia sẻ SMB (mã Windows {code}). "
                                 "Kiểm tra tên tài khoản, mật khẩu, quyền đọc và kết nối mạng.")
    elif not Path(path).is_absolute():
        raise ValueError("Hãy nhập đường dẫn tuyệt đối trên máy chủ chạy dashboard.")
    folder = Path(path).resolve()
    if not folder.is_dir():
        raise ValueError("Thư mục nguồn không tồn tại hoặc tài khoản chạy dashboard không có quyền đọc.")
    # Verify access to directory listing without modifying its contents.
    with os.scandir(folder) as entries:
        next(entries, None)
    return folder
