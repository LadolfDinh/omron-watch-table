# omron-watch-table: quy ước cho Claude

## Bất biến
- **Chỉ đọc PLC.** `wt/fins.py` chỉ có 0101 (đọc vùng nhớ), 0501, 0601. Không thêm lệnh ghi (0102, 0103…) hay lệnh đổi chế độ (0401/0402), trừ khi người dùng yêu cầu rõ. Khi đó lệnh mới phải nằm sau một tùy chọn CLI riêng, có xác nhận. PLC đang điều khiển máy thật.
- Chỉ dùng thư viện chuẩn Python 3.12. Không thêm phụ thuộc pip.
- Output console là ASCII (máy chạy cp936). Giao diện web và JSON thì UTF-8.
- Trước khi báo xong mọi thay đổi code, chạy `python -m unittest discover -s tests -v`. Test e2e dùng `wt/sim.py` trên cổng ngẫu nhiên.

## Dùng app để debug chương trình PLC
Kiểm tra app có đang chạy không: `python watch.py snap` báo "web" là dữ liệu sống; nếu báo "tu file" thì kiểm tra thời gian của dữ liệu.

1. Xem chuyện gì vừa xảy ra: `python watch.py events --last 100`. Các dòng `***` là sự kiện hệ thống (mất kết nối, đổi chế độ PLC).
   - Trong `live/<project>/events.log`, sau mỗi dòng `*** KET NOI PLC OK` có khối `=== GIA TRI BAN DAU ===`: giá trị của mọi địa chỉ lúc kết nối, dạng `W15.01     = 0`. Khối này không có trong web API, nên khi app đang chạy thì `events` không hiện nó; đọc thẳng file. Muốn biết giá trị của một địa chỉ tại thời điểm T: lấy khối ban đầu gần nhất trước T, rồi áp các dòng `cũ -> mới` sau đó.
   - Cần PV timer, hoặc giá trị của địa chỉ đang bị ẩn khỏi log: dùng `live/<project>/history/history_*.csv` (toàn bộ giá trị, mặc định mỗi 1 s, cột `thoi_gian`; cột CIO có tiền tố `CIO`, timer có thêm cột `_PV`). File lớn, nên lọc theo cột và khoảng thời gian bằng script thay vì đọc cả file.
2. Xem trạng thái hiện tại theo nhóm: `snap --cat input,output`, `snap --cat bit_status --nonzero`, `snap --grep "<địa chỉ|từ khóa>"`.
3. Đối chiếu với code: comment và rung ghi/đọc của từng địa chỉ có trong `live/<project>/meta.json` (trường `writers`, `readers`).
4. Một số giới hạn cần nhớ:
   - Chu kỳ đọc mặc định 200 ms, nên xung chỉ kéo dài 1 scan sẽ không thấy được.
   - Timer PV đọc theo BCD.
   - PLC cắm USB (`--usb`, hoặc tự chọn khi `.cxt` có `NET:SYNCUSB`): driver Omron chỉ cho một chương trình mở cổng. Tiến trình `CXSDI_PortMan` đang chạy nghĩa là CX-Programmer đang online; nhờ người dùng bấm Ctrl+W trước.
   - Địa chỉ đổi liên tục bị tạm ẩn khỏi log 30 s; giá trị trên giao diện vẫn cập nhật.

`watch_table.bat` gọi `watch.py launch` (menu chọn file, PLC thật/giả lập, mở trình duyệt). Khi test menu, chỉ dùng chế độ giả lập hoặc `--ip 127.0.0.1` trỏ tới `sim`, thêm `--no-browser`. Sau khi test, xóa `live/launcher.json` để lựa chọn của người dùng không bị ghi đè.

Không tự chạy `run`, `read`, `ping` hoặc `launch` tới PLC thật (qua IP hay `--usb`) nếu người dùng chưa yêu cầu. Gửi FINS tới thiết bị ngoài hiện trường là việc cần người dùng đồng ý. Với `sim` trên 127.0.0.1 thì không cần hỏi.
