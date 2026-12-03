Dashboard web đọc lịch sử kiểm tra quy trình, ảnh và video trong thư mục nguồn; có thể đổi cấu hình ngay trên giao diện.

**Bản cập nhật output CSV:** hỗ trợ trực tiếp mẫu `output.zip` đã cung cấp:
5 sự kiện, 4 NG và 1 OK; 4 sự kiện có ảnh/video, sự kiện 08:30:51 thiếu media.
Giữ tương thích với output Excel cũ. Không cần chuyển CSV sang Excel.

### Bắt đầu nhanh với output mới

1. Giải nén gói dashboard này.
2. Chạy `dashboard/run.bat` trên Windows, mở `http://localhost:8989`.
3. Đăng nhập bằng mật khẩu đã lưu (cài mới mặc định `1234`).
4. Mở **Cài đặt**, chọn thư mục `output` đã giải nén, ví dụ `D:\\output`.
   Chọn chính thư mục chứa `lich_su_2026-12-03.csv` và `2026-12`, không chọn `2026-12/03`.
5. Nhập mật khẩu dashboard hiện tại và lưu. Hoặc nếu đã chọn đúng nguồn, bấm **Quét ngay**.

Gói có `sample_output_csv/` chứa dữ liệu mới được cung cấp, để thử mà không dùng chia sẻ mạng.
Chọn đường dẫn tuyệt đối tới thư mục này trong Cài đặt.
`sample_output/` tiếp tục chứa dữ liệu Excel cũ để kiểm thử tương thích.

**Nâng cấp:** dừng dashboard và sao lưu `data/`; thay mã ứng dụng, giữ nguyên toàn bộ `data/`
(đặc biệt `.session_key`, `settings.sqlite3` và các DB sự kiện).
Cột mới được thêm tự động vào SQLite, không xóa xác minh/ghi chú/audit cũ.
Nếu dashboard cũ từng đọc nhầm output phẳng thành camera `2026-12` hoặc sự kiện chỉ-media,
bản cập nhật không tự xóa/gộp lịch sử đó vì chưa có đủ định danh để chuyển xác minh an toàn.
Dữ liệu đúng từ CSV sẽ được bổ sung; cần kiểm tra lịch sử cũ trước khi quyết định xử lý.

## 1. Cấu hình mặc định theo yêu cầu

| Thiết lập | Giá trị ban đầu |
|---|---|
| Thư mục nguồn | `\\172.17.108.135\pe\ttd3` |
| Mật khẩu truy cập chia sẻ mạng | `Pe2011` |
| Tài khoản truy cập mạng | Để trống: dùng danh tính Windows hiện tại |
| Mật khẩu đăng nhập dashboard | `1234` |
| Cổng mặc định | `8989` |
| Chu kỳ quét | 5 giây |

Mặc định được khởi tạo lần đầu. Sau đó cấu hình đã lưu trong dashboard được ưu tiên,
kể cả khi khởi động lại hoặc biến môi trường ban đầu thay đổi.

**Quan trọng:** Mật khẩu mạng và mật khẩu dashboard là hai mật khẩu riêng.
Chia sẻ Windows có thể yêu cầu tên tài khoản như `DOMAIN\user` hoặc `máy-chủ\user`.
Gói ứng dụng không đoán hoặc tự đặt tên tài khoản mà bạn chưa cung cấp.

## 2. Chạy trên Windows — phù hợp với đường dẫn UNC

1. Giải nén ZIP, mở thư mục `dashboard`.
2. Cài Python 3.10 trở lên, thêm Python vào PATH.
3. Chạy `run.bat` (hoặc `run.ps1`).
4. Mở `http://localhost:8989`.
5. Đăng nhập bằng `1234`.
6. Bấm **Cài đặt** ở góc trên để đổi đường dẫn, tài khoản/mật khẩu mạng hoặc mật khẩu dashboard.

Lần cài thư viện đầu tiên cần Internet hoặc kho gói nội bộ. Sau khi cài, dashboard không cần CDN/dịch vụ bên ngoài.
Nếu PowerShell chặn script, dùng `run.bat` hoặc chạy thủ công:

```powershell
cd D:\dashboard
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Nếu cần tạo bản xem H.264, cài FFmpeg và thêm thư mục `bin` vào PATH.
Kiểm tra bằng `ffmpeg -version`; có thể đặt biến `FFMPEG_BIN` trỏ tới `ffmpeg.exe`.

Đường dẫn nguồn được truy cập từ **máy chạy dashboard**, không phải máy đang mở trình duyệt.
Ứng dụng kết nối SMB bằng Windows API, không đưa mật khẩu vào dòng lệnh,
không cần gán ký tự ổ đĩa và không tự ngắt các ổ/kết nối mạng khác.

Nếu chưa truy cập được chia sẻ mạng, ứng dụng vẫn mở trang đăng nhập và Cài đặt.
Nhập tên tài khoản đúng, mật khẩu và đường dẫn rồi lưu lại.
Thông báo quét lỗi hiển thị trong **Thông tin nguồn dữ liệu**; dữ liệu đã đọc được không bị đánh dấu mất chỉ vì thư mục bị mất kết nối.

### Windows báo lỗi 1219

Windows đã có kết nối tới cùng máy chủ bằng tài khoản khác.
Hãy kiểm tra/ngắt kết nối cũ trên máy chạy ứng dụng, trong cùng ngữ cảnh tài khoản Windows,
rồi thử lại. Dashboard không tự ngắt vì có thể ảnh hưởng ứng dụng khác.
Windows có thể tái sử dụng phiên SMB đang mở; việc lưu mật khẩu không đảm bảo Windows đã
yêu cầu xác thực mới nếu hệ điều hành đang có một phiên hợp lệ.

Nếu chạy bằng Task Scheduler/service, tài khoản chạy tác vụ phải có quyền truy cập mạng.
Các kết nối ổ của phiên Windows khác có thể không dùng được trong service.

## 3. Đổi cấu hình trong dashboard

Trong **Cài đặt**:

- **Đường dẫn nguồn:** đường dẫn tuyệt đối của thư mục nguồn trên máy chủ.
- **Tài khoản mạng:** có thể thay đổi; để trống dùng danh tính Windows hiện tại.
- **Mật khẩu mạng:** nhập mới để thay đổi; để trống giữ mật khẩu đã lưu.
  Tích **Xóa mật khẩu truy cập mạng đã lưu** nếu muốn bỏ mật khẩu.
- **Mật khẩu dashboard mới:** nhập và xác nhận; để trống giữ nguyên.
- **Mật khẩu dashboard hiện tại:** bắt buộc để xác nhận việc thay đổi.

Đường dẫn/thông tin truy cập mới được kiểm tra trước khi lưu. Không tự tạo thư mục nguồn.
Nếu nguồn không truy cập được, ứng dụng không thay thế cấu hình đang dùng.
Riêng đổi mật khẩu dashboard vẫn thực hiện được khi nguồn mạng đang offline.

Thay đổi có hiệu lực ngay, không cần khởi động lại.
Đổi mật khẩu dashboard yêu cầu các phiên khác đăng nhập lại; phiên vừa đổi vẫn được giữ.

Mỗi nguồn có một cơ sở dữ liệu xác minh riêng. Khi đổi đường dẫn:
- Không trộn ảnh/video hoặc trạng thái xác minh của hai nguồn.
- Lịch sử cũ không bị xóa.
- Chọn lại đường dẫn nguồn cũ để xem lịch sử và xác minh của nguồn đó.

Dashboard dùng **một mật khẩu chung**, không có phân quyền từng người.
Người đăng nhập và biết mật khẩu hiện tại có thể đổi cấu hình.

## 4. Truy cập từ máy khác trong LAN

- Máy chủ mở `http://localhost:8989`.
- Máy khác mở `http://IP-MAY-CHU:8989`.
- Cho phép TCP 8989 trong firewall, chỉ trong subnet LAN được phép.
- Không port-forward ra Internet. Không bật Flask debug.
- Có thể đổi `HOST` và `PORT` bằng biến môi trường.

Ứng dụng sử dụng Waitress và mặc định bind `0.0.0.0:8989`.

**Bảo mật:** `1234` là mật khẩu yếu, chỉ nên dùng lúc cài đặt.
Nên đổi sang mật khẩu dài ít nhất 12 ký tự ngay sau lần đăng nhập đầu.
HTTP không mã hóa mật khẩu/cookie/video trên đường truyền.
Chỉ dùng trong LAN tin cậy; dùng HTTPS qua reverse proxy hoặc VPN nếu cần bảo vệ đường truyền.

## 5. Linux / Docker

Đường dẫn `\\172.17.108.135\pe\ttd3` không phải đường dẫn có thể đọc trực tiếp trong Linux.
Quản trị viên cần mount SMB/CIFS trước bằng tài khoản có quyền đọc,
sau đó nhập đường dẫn mount Linux trong Cài đặt.
Dashboard không chạy lệnh mount, không yêu cầu quyền quản trị và không tự kết nối UNC trên Linux.

Chạy Python trực tiếp:

```bash
cd /path/to/dashboard
bash run.sh
```

Ứng dụng vẫn mở giao diện nếu đường dẫn UNC mặc định chưa dùng được.
Đăng nhập `1234`, chọn đường dẫn mount, ví dụ `/mnt/ttd3`.

Docker Compose:

```bash
cp .env.example .env
# Sửa OUTPUT_DIR trong .env thành thư mục đã mount SMB trên host.
docker compose up -d --build
```

Compose bind-mount thư mục host vào `/app/output` ở chế độ `ro`.
Trong dashboard Docker, đường dẫn nguồn là **`/app/output`**, không phải UNC hay đường dẫn host.
Đổi sang thư mục khác trong giao diện chỉ có tác dụng nếu thư mục đó đã được mount vào container.
Đổi mount trên host cần sửa `.env`/Compose và tạo lại container.

SQLite, cài đặt và cache được giữ trong volume `dashboard_data`.
Compose mặc định có thể dùng `sample_output` để thử, nhưng muốn dữ liệu thật phải sửa mount.
`.env` chỉ tự được đọc bởi Compose; chạy Python trực tiếp cần đặt biến môi trường.

## 6. Các chức năng được giữ lại

- Thống kê tổng, OK, NG, chờ xác minh và số sự kiện có/thiếu video.
- Biểu đồ theo ngày/camera; lọc ngày, camera, loại kiểm tra/vi phạm, OK/NG, trạng thái xác minh.
- Tìm kiếm nguyên nhân, mã sự kiện, mã chu trình, camera, loại và ghi chú.
- Hiển thị nguyên nhân trên danh sách; chi tiết có kết quả quy trình, mã sự kiện và mã chu trình.
- Phân biệt kết quả quy trình `OK/NG` và trạng thái xác minh; hỗ trợ `Không áp dụng` cho sự kiện OK.
- Danh sách phân trang; bấm dòng để xem ảnh/video, tải file bằng chứng.
- Lưu xác minh, ghi chú và lịch sử thao tác riêng trong SQLite.
- Chống ghi đè xác minh khi hai máy cùng sửa; CSRF và giới hạn thử đăng nhập.
- Xuất `.xlsx` theo bộ lọc.
- Tự quét mỗi 5 giây và nút **Quét ngay**.
- Tạm dùng dữ liệu đã đọc trong tiến trình hiện tại nếu CSV/Excel đang được ghi hoặc lỗi định dạng.
- Giữ lịch sử nếu CSV/workbook/media bị xóa sau lần quét thành công.
- Video HTTP Range để tua; tùy chọn tạo bản H.264 bằng FFmpeg, không sửa video gốc.
- CSV/Excel/media/registry nguồn chỉ được đọc; không ghi ngược vào chia sẻ mạng.

Dữ liệu mẫu được giữ trong `sample_output/` để kiểm thử.
Gói này không kèm SQLite, khóa phiên hoặc cache từ phiên chạy cũ.

## 7. Cấu trúc nguồn được hỗ trợ

### Output CSV mới (mẫu người dùng cung cấp)

```text
output/
├── lich_su_2026-12-03.csv
└── 2026-12/
    └── 03/
        ├── evt1_571afc3e_20261203_085448_e572e871.jpg
        └── evt1_571afc3e_20261203_085448_e572e871.mp4
```

CSV dùng UTF-8, chấp nhận BOM, phân cách bằng dấu phẩy. Ngày lấy từ tên
`lich_su_YYYY-MM-DD.csv`; giờ hỗ trợ `HH:MM:SS` hoặc `HH:MM`.

| Cột CSV | Ý nghĩa trên dashboard |
|---|---|
| Thời gian | Thời điểm sự kiện, ghép với ngày từ tên file |
| Camera | Camera trực tiếp từ dữ liệu, không lấy tên thư mục `2026-12` |
| Loại vi phạm | Loại kiểm tra/vi phạm |
| Trạng thái | Kết quả quy trình OK/NG, tách khỏi trạng thái xác minh |
| Nguyên nhân | Nội dung đầy đủ trong chi tiết, danh sách và xuất Excel |
| Trạng thái xác minh | Trạng thái nguồn; xác minh trên dashboard lưu riêng |
| Mã sự kiện | UUID đầy đủ của sự kiện, ưu tiên để định danh ổn định |
| Mã chu trình | UUID chu trình, hiển thị/xuất/tìm kiếm |
| Ảnh | Đường dẫn tương đối đến ảnh |
| Video | Đường dẫn tương đối đến video |

4 cột bắt buộc: `Thời gian`, `Camera`, `Loại vi phạm`, `Trạng thái xác minh`.
Các cột mới được đọc khi có mặt. Cột xác minh để trống sẽ mặc định `Không áp dụng`
nếu kết quả là `OK`, còn lại là `Chờ xác minh`.

**Ghép bằng chứng:**
- Ưu tiên đúng đường dẫn `Ảnh`/`Video` trong CSV; không suy luận UUID từ tên media.
  Ví dụ mã sự kiện `9560dfc79cbd4be385d339bd3afb9829` gắn với media kết thúc `e572e871`.
- Đường dẫn tương đối được giải từ thư mục chứa CSV; nếu file không tồn tại tại đó,
  kiểm tra đường dẫn tương đối từ gốc nguồn. Hỗ trợ `/` và `\` trong đường dẫn.
- Không chấp nhận đường dẫn tuyệt đối, `..` hoặc symlink ra ngoài nguồn.
- Media đã được CSV tham chiếu không tạo thêm sự kiện chỉ-media.
- Đường dẫn media thiếu file vẫn được giữ; giao diện báo file không còn tồn tại.
  File xuất hiện hoặc bị xóa sau đó sẽ được cập nhật, không cần sửa CSV.
- Không có registry cũng đọc được đầy đủ mã sự kiện và mã chu trình.
- Nếu cùng thời gian nhưng có đường dẫn riêng, các sự kiện vẫn ghép đúng bằng chứng.
- Chỉ khi không có đường dẫn, thử ghép duy nhất theo đúng camera/thời gian tới giây.
  Không đoán theo thời gian gần nhất.

Mã dashboard của CSV dựa vào camera + mã sự kiện khi có UUID.
Đảo thứ tự dòng/đổi nguyên nhân không làm mất xác minh.
Đổi mã sự kiện hoặc camera sẽ tạo định danh khác. Khi không có mã sự kiện, dùng
file/camera/thời gian/loại/thứ tự dòng trùng làm định danh dự phòng.
Mã sự kiện trùng trong cùng camera ở một file được báo lỗi, không gán tùy tiện.

### Output Excel cũ

```text
thu_muc_nguon/
├── excel_log_registry.json
└── CAMERA/
    ├── lich_su_YYYY-MM-DD.xlsx
    └── YYYY-MM/DD/
        ├── ten_YYYYMMDD_HHMMSS_<8-32 ky tu hex>.jpg
        └── ten_YYYYMMDD_HHMMSS_<8-32 ky tu hex>.mp4
```

Excel phải có 4 cột: `Thời gian`, `Camera`, `Loại vi phạm`, `Trạng thái xác minh`.
Ngày lấy từ tên workbook. Media tìm đệ quy; tên camera lấy từ thư mục camera
cấp đầu tiên dưới nguồn. Chỉ ghép khi đúng camera và thời gian đến giây, có duy nhất
một dòng Excel và một bộ media. Không tự ghép khi có nhiều dòng trùng thời gian.
Mã sự kiện Excel cũ vẫn dựa vào file/sheet/camera/thời gian/loại/thứ tự dòng trùng.

Cả hai định dạng có thể được đọc đệ quy từ cùng gốc nguồn.
Nếu cùng một sự kiện được xuất đồng thời thành cả CSV và Excel, dashboard không tự
gộp hai bản ghi; nên chọn nguồn không chứa bản log trùng lặp.

**Xuất dữ liệu:** vẫn dùng `.xlsx`, bổ sung `Trạng thái (OK/NG)`, `Nguyên nhân`,
`Mã chu trình`; file nguồn được ghi nhãn chung `File nguồn`.
CSV/Excel gốc không bị chỉnh sửa.

## 8. Lưu trữ, nâng cấp và sao lưu

Trong `data/`:
- `settings.sqlite3`: đường dẫn, tài khoản mạng, mật khẩu mạng đã mã hóa, băm mật khẩu dashboard,
  phiên bản đăng nhập và ánh xạ nguồn/cơ sở dữ liệu.
- `dashboard.sqlite3`: lịch sử nguồn khởi tạo đầu tiên.
- `source_<hash>.sqlite3`: lịch sử của các nguồn được chuyển sang sau đó.
- `.session_key`: khóa phiên, cũng được dùng để dẫn xuất khóa mã hóa mật khẩu mạng.
- `video_cache/`: bản xem H.264.

Bảo vệ quyền đọc thư mục `data/`: người đọc cả `.session_key` và cấu hình có thể giải mã mật khẩu mạng.
Mã hóa tại chỗ không thay thế kiểm soát quyền trên máy chủ.
Không xóa/đổi `.session_key` hoặc `DASHBOARD_SECRET` khi đang giữ cấu hình mã hóa;
việc đổi khóa có thể khiến mật khẩu mạng đã lưu không giải mã được.

Sao lưu: dừng ứng dụng rồi sao chép toàn bộ `data/`; sao lưu nguồn riêng.
Không xóa DB nếu cần giữ xác minh và lịch sử.
Chỉ chạy một tiến trình dashboard; không dùng nhiều worker cùng quản lý cài đặt/quét.

Nâng cấp bản cũ: dừng ứng dụng, sao lưu `data/`, thay mã nguồn nhưng giữ `data/`.
Nếu `data/` cũ chứa lịch sử của nguồn khác, ở lần khởi tạo cài đặt đầu tiên
hãy đặt `OUTPUT_DIR` thành **nguồn cũ** để gắn DB cũ đúng nguồn.
Sau đó dùng Cài đặt để chuyển sang `\\172.17.108.135\pe\ttd3`.
Gói mới không ghi đè dữ liệu cũ, nhưng người giải nén cần tránh xóa thư mục dữ liệu.

### Biến môi trường

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| OUTPUT_DIR | `\\172.17.108.135\pe\ttd3` | Nguồn ban đầu, khi chưa có cài đặt |
| NETWORK_USERNAME | Trống | Tài khoản mạng ban đầu |
| NETWORK_PASSWORD | `Pe2011` | Mật khẩu mạng ban đầu |
| DASHBOARD_PASSWORD | `1234` | Mật khẩu dashboard ban đầu |
| DASHBOARD_DATA_DIR | `data` cạnh app.py | Nơi lưu cấu hình, DB, khóa và cache |
| DASHBOARD_SECRET | Tạo/lưu trong `.session_key` | Khóa session/mã hóa; cần giữ ổn định |
| HOST | `0.0.0.0` | IP lắng nghe |
| PORT | `8989` | Cổng HTTP |
| SCAN_SECONDS | `5` | Chu kỳ quét, tối thiểu 2 giây |
| FFMPEG_BIN | `ffmpeg` | Executable FFmpeg |

## 9. Kiểm thử

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

31 kiểm thử backend đã chạy thành công trong môi trường tạo gói:
- 14 kiểm thử cũ: Excel, xác minh/audit, Range/CSRF, xuất dữ liệu, giữ lịch sử,
  thời gian trùng, H.264, cài đặt/mật khẩu/mã hóa/chuyển nguồn.
- 17 trường hợp CSV mới: số liệu mẫu; ghép đường dẫn khác UUID; lọc OK/NG/nguyên nhân/chu trình;
  xuất Excel; xác minh qua quét lại/đảo dòng/khởi động lại; media xuất hiện/mất;
  giữ lịch sử khi CSV bị xóa; CSV lỗi/ghi dở; chặn 4 kiểu đường dẫn không an toàn;
  trùng thời gian có đường dẫn riêng; CSV trong thư mục camera và đường dẫn Windows;
  trạng thái Không áp dụng; quyền truy cập/Range/nguồn chỉ đọc; migration DB;
  CSV bị xóa đồng thời mất một ảnh.

**Chưa kiểm thử kết nối SMB thật tới `172.17.108.135`, Windows API trên máy của bạn,
giao diện chạy trong trình duyệt, firewall, service hoặc Docker trong hạ tầng thực tế.**
Kiểm thử connector mạng dùng mock, không chứng minh tài khoản/mật khẩu đã truy cập được máy chủ.
