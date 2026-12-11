# omron-watch-table

Watch table thời gian thực cho PLC Omron CP2E qua mạng (**FINS/UDP**) hoặc **cáp USB**.

App đọc chương trình `.cxt` để tự lập danh sách theo dõi: toàn bộ I/O, các bit trạng thái, thanh ghi trạng thái và thanh ghi giao tiếp HMI/SCADA. Sau đó app đọc giá trị từ PLC đang chạy và hiển thị theo ba cách:
- giao diện web;
- lệnh CLI;
- file trong `live/`, để Claude đọc khi debug.

**App chỉ đọc.** Code không có lệnh FINS ghi nào.

## Yêu cầu
Python 3.12 trở lên. Chỉ dùng thư viện chuẩn, không cần `pip install`.

## Cách nhanh nhất: `watch_table.bat`
Bấm đúp vào `watch_table.bat`:
1. Chọn chương trình PLC trong danh sách. App tìm mọi file `.cxt` trong thư mục chứa app (thư mục cha), bỏ qua các thư mục bản cũ như `old/`. Cũng có thể kéo thả file `.cxt` vào cửa sổ, hoặc kéo thả thẳng lên file bat.
2. Chọn **1 = PLC thật qua mạng** (hỏi IP và node FINS của máy này), **2 = PLC giả lập** (demo, giá trị ngẫu nhiên) hoặc **3 = PLC thật qua USB**. File `.cxt` khai báo kết nối USB (`NET:SYNCUSB`) thì mặc định là 3.
3. Trình duyệt tự mở http://127.0.0.1:8765. Đóng cửa sổ đen hoặc bấm Ctrl+C để dừng.

Lựa chọn lần trước (file, chế độ, IP, node) được nhớ trong `live/launcher.json`, nên lần sau chỉ cần bấm Enter. Nếu app đang chạy sẵn, bat chỉ mở trình duyệt tới phiên đó, không chạy thêm phiên thứ hai đọc PLC. Muốn thêm tùy chọn (`--local-port 9600`, `--timer-binary`…), sửa dòng `launch` trong file bat.

## Chạy thử không cần PLC (PLC giả lập)
File `examples/vi_du.cxt` là chương trình ví dụ để chạy thử, không import được vào CX-Programmer. Mở hai terminal trong thư mục này:
```
python watch.py sim  examples\vi_du.cxt --port 19600
python watch.py run  examples\vi_du.cxt --ip 127.0.0.1 --port 19600 --plc-node 1 --node 2
```
Sau đó mở http://127.0.0.1:8765. PLC giả lập tự lật ngẫu nhiên đầu vào, bit, thanh ghi và chạy timer.

## Chạy với PLC thật
1. Kiểm tra kết nối:
   ```
   python watch.py ping --ip 192.168.250.1
   ```
   Lệnh này in ra model PLC và chế độ RUN/MONITOR/PROGRAM.
2. Theo dõi:
   ```
   python watch.py run FILE.cxt
   ```
   IP được lấy từ file `.cxt`; dùng `--ip` để đổi.
3. Mở http://127.0.0.1:8765.

| Tùy chọn | Ý nghĩa |
|---|---|
| `--node N` | Node FINS của máy này. Mặc định là octet cuối của IP máy này. **Phải khác node của SCADA** nếu SCADA cũng đang nói chuyện với PLC. |
| `--plc-node N` | Node FINS của PLC. Mặc định là octet cuối của IP PLC. |
| `--local-port 9600` | Dùng khi PLC không trả lời: một số cấu hình FINS chỉ trả lời về cổng 9600. |
| `--interval 0.2` | Chu kỳ đọc (giây). Xung chỉ kéo dài 1 scan (DIFU, `@`) sẽ không thấy được; hãy theo dõi bit được chốt. |
| `--timer-binary` | Dùng khi PLC để timer ở chế độ nhị phân. Mặc định PV được hiểu là BCD (khớp với `TIM 100 #50` = 5.0 s). |
| `--http-host 0.0.0.0` | Mở web cho máy khác trong mạng xem. Mặc định chỉ mở trên máy này. |
| `--csv-every 1` | Chu kỳ ghi CSV lịch sử (giây, mặc định 1). `0` = tắt. Dùng được cho cả `run` và `launch`. |

Nếu PLC không trả lời, lần lượt kiểm tra:
- máy tính có cùng subnet với PLC không;
- Windows Firewall có cho `python` nhận UDP không;
- giá trị `--node` / `--plc-node`;
- thử thêm `--local-port 9600`.

## Chạy với PLC cắm USB
Dùng cho CP2E-S/E (không có Ethernet) và CP2E-N cắm cáp USB. Cần driver USB của Omron, có sẵn khi cài CX-Programmer.
```
python watch.py ping --usb
python watch.py run FILE.cxt
```
- File `.cxt` khai báo USB (`NET:SYNCUSB`) thì app tự dùng USB; các file khác thêm `--usb`.
- **CX-Programmer phải offline (Ctrl+W).** Cổng USB chỉ cho một chương trình dùng: CX-Programmer đang online thì app báo `dang bi chiem`, và khi app đang chạy thì CX-Programmer không online được.
- Báo `khong thay PLC`: kiểm tra cáp USB và nguồn PLC. App tự thử kết nối lại mỗi giây.
- Chỉ hỗ trợ một PLC USB trên mỗi máy (cổng `OMR0`). Không cần IP hay node.

## Giao diện
- Các tab theo nhóm, có ô tìm kiếm (phím `/`), và bộ lọc "chỉ ON/≠0", "đổi trong 10 s".
- Bấm vào một dòng để xem rung nào ghi và rung nào đọc địa chỉ đó.
- Khung bên phải là nhật ký thay đổi. Bấm vào một thay đổi để nhảy tới dòng tương ứng. Phím `P` để tạm dừng.
- Ô vừa đổi giá trị sẽ sáng lên. Khi mất kết nối, giá trị chuyển sang màu mờ.

## Phân loại (tự động, từ luồng dữ liệu trong chương trình)
| Nhóm | Cách nhận biết |
|---|---|
| Đầu vào / Đầu ra | bit CIO có word < 100 / ≥ 100 |
| Bit trạng thái | chương trình ghi bằng OUT, SET, KEEP, DIFU…, hoặc ghi cả word chứa bit đó |
| Bit từ HMI/SCADA | chương trình chỉ đọc hoặc chỉ RSET (nút nhấn, xung từ HMI, W15.00…) |
| Thanh ghi trạng thái | chương trình ghi giá trị khác 0 và có đọc lại (bước, mã lỗi, vị trí…) |
| Giao tiếp vào | chương trình chỉ đọc hoặc chỉ xóa về 0 (D1004, D106-107, cài đặt D1101…) |
| Giao tiếp ra | chương trình ghi nhưng không đọc lại (W100 số trang HMI, D1002-1003…) |
| Timer / Counter | bit hoàn thành + PV (kèm SV lấy từ chương trình) |
| Khai báo, không dùng | có trong bảng symbol nhưng chương trình không dùng |

Đây là suy luận từ code, không phải tài liệu: một số địa chỉ có thể bị xếp sai nhóm. Xem danh sách đầy đủ bằng `python watch.py catalog FILE.cxt --list all` hoặc `--csv out.csv`.

### App đọc những địa chỉ nào
- Mọi bit, word, timer, counter là toán hạng trong mnemonic của chương trình (kể cả toán hạng viết bằng tên symbol). Lệnh 32 bit (`MOVL`, `=L`…) thì đọc thêm word cao.
- Trong bảng symbol: mọi địa chỉ CIO, và các địa chỉ W/H/D có comment thật dù chương trình không dùng (nhóm "Khai báo, không dùng"). Symbol rác tự sinh (`BOOL,,W15.00`) không được thêm.
- **Không đọc:** địa chỉ chỉ có trên HMI/SCADA mà chương trình không đụng tới; cờ hệ thống viết bằng tên (`P_On`, `P_1s`, `CF`…); `TR`. Với địa chỉ gián tiếp (`@D100`, `*D100`), app chỉ đọc D100 (con trỏ), không đọc ô nó trỏ tới. Với lệnh khối (`XFER`, `BSET`…), app chỉ đọc word đầu tiên. Gặp lệnh lạ thì `catalog` in "Lenh chua biet".
- Để giảm số lệnh FINS, app đọc gộp cả dải word (có thể gồm các word nằm giữa) nhưng chỉ hiển thị và ghi lại những địa chỉ trong danh sách trên. Ví dụ chương trình chỉ dùng W15.01 thì W15.03 không xuất hiện.

## Lịch sử: giá trị ban đầu và CSV
- **`events.log`**: mỗi lần kết nối PLC (lúc bắt đầu và mỗi lần kết nối lại), app ghi một khối `=== GIA TRI BAN DAU ... ===` chứa giá trị của **mọi** địa chỉ, dạng `W15.01     = 0  | comment` (timer: `= 0 PV=50`). Sau khối này là các dòng thay đổi `cũ -> mới`. Như vậy chỉ cần events.log là dựng lại được trạng thái tại mọi thời điểm, trừ PV timer và địa chỉ đang bị tạm ẩn vì đổi liên tục. Khối này chỉ nằm trong file, không hiện trong khung nhật ký trên web.
- **`live/<project>/history/history_YYYYMMDD_HHMMSS.csv`**: mỗi `--csv-every` giây ghi một dòng chứa **toàn bộ** giá trị, kể cả PV timer và địa chỉ đang bị ẩn khỏi log. Dòng đầu tiên được ghi ngay lúc kết nối, dòng cuối lúc dừng app.
  - Cột `thoi_gian` là thời điểm đọc, tính đến ms. Mỗi địa chỉ một cột; timer/counter có thêm cột `<tên>_PV`; word 32 bit (D106) là số 32 bit, word cao (D107) vẫn có cột riêng.
  - Tên cột của địa chỉ CIO có thêm tiền tố `CIO` (`CIO0.00`, `CIO100.02`), vì Excel tự đổi tiêu đề `0.00` thành số 0.
  - Mất kết nối thì không ghi dòng nào. Ô trống nghĩa là lần đó không đọc được địa chỉ.
  - Mỗi lần chạy app, hoặc khi sang ngày mới, app tạo file mới (cột có thể khác nhau giữa các bản `.cxt`). Ý nghĩa từng cột: `python watch.py catalog FILE.cxt --csv cot.csv`.
  - Dung lượng ở chu kỳ 1 s: khoảng 2 MB/giờ với 241 cột, khoảng 7 MB/giờ với ~900 cột. App không tự xóa file cũ.
  - Trong lúc app chạy, file CSV mới nhất vẫn đang được ghi. Muốn xem bằng Excel thì chép ra một bản khác, hoặc mở ở chế độ chỉ đọc. Nếu ghi bị lỗi, cửa sổ đen in `CANH BAO: khong ghi duoc CSV ...` một lần; app vẫn đọc PLC bình thường và thử ghi lại ở chu kỳ sau.

## Dành cho Claude
Khi app đang chạy:
```
python watch.py snap --changed 30              # cái gì vừa đổi trong 30 s
python watch.py snap --cat output,bit_status --nonzero
python watch.py snap --grep "W15|D3$|hang rao"
python watch.py events --last 80 --grep "W15.01|D3"
python watch.py read --cxt FILE.cxt W15.01 D600 T100      # đọc 1 lần, không cần app chạy
```
File trong `live/<project>/`:
- `snapshot.txt` (ASCII, cập nhật mỗi giây);
- `snapshot.json`;
- `meta.json` (danh sách địa chỉ, rung ghi/đọc);
- `events.log` (khối giá trị ban đầu mỗi lần kết nối + mọi thay đổi kèm thời điểm, tính đến ms);
- `history/*.csv` (toàn bộ giá trị mỗi `--csv-every` giây).

## Cấu trúc
```
watch_table.bat bam dup de chay (goi: python watch.py launch)
watch.py        CLI
wt/addr.py      địa chỉ + mã vùng nhớ FINS
wt/cxt.py       đọc .cxt
wt/catalog.py   phân tích ghi/đọc, phân loại
wt/fins.py      FINS client chỉ đọc, qua UDP hoặc USB (0101, 0501, 0601)
wt/poller.py    kế hoạch đọc gộp dải, vòng poll, lịch sử, file live/ (events.log, history/*.csv)
wt/web.py       HTTP server + API
wt/sim.py       PLC giả lập
ui/index.html   giao diện
examples/       file .cxt ví dụ
tests/          python -m unittest discover -s tests -v
```

## Hướng phát triển
- Vẽ trend từ `history/*.csv` (CSV đã có).
- Danh sách ghim (pin) và đặt tên riêng cho từng dự án.
- Mô phỏng chạy logic ladder của chính file `.cxt` trong PLC giả lập.
- MCP server để Claude đọc trực tiếp mà không cần gọi CLI.
