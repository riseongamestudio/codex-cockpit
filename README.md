# Codex Cockpit

Ứng dụng Windows theo dõi hội thoại Codex, quota và tác vụ, kèm ứng dụng Android để dùng từ điện thoại. Giao diện tối, đọc chat, gửi tin, trả lời câu hỏi và duyệt yêu cầu của các chat do Cockpit quản lý.

## Tải về và dùng

Tải hai file trong [Releases](https://github.com/riseongamestudio/codex-cockpit/releases/latest):

- **Windows:** `CodexCockpit-windows-x64.zip`. Giải nén cả thư mục, chạy `CodexCockpit.exe`; giữ `_internal` bên cạnh. Không cần cài Python.
- **Android:** `CodexCockpit-android.apk`. Cài APK, mở ứng dụng và chọn PC được tìm thấy trong cùng Wi-Fi.

Windows 10/11 x64, .NET Framework 4.8 và [WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/) là yêu cầu hệ thống; ứng dụng kiểm tra WebView2 khi mở. Android 8.0 trở lên dùng System WebView.

Để tạo và điều khiển chat, PC cần [Codex](https://github.com/openai/codex) đã đăng nhập. Dữ liệu Codex có sẵn trên PC được đọc tại chỗ. Bản tải về không chứa tài khoản, token, lịch sử hoặc cấu hình pool của người phát triển.

## Điện thoại: LAN và Tailscale

1. Mở Cockpit trên PC và điện thoại trong cùng Wi-Fi. Chọn tên PC, bấm kết nối.
2. Điện thoại gửi yêu cầu ghép nối. Trên PC chọn **Cho phép** một lần.
3. Ứng dụng lưu danh tính PC và chứng minh kết nối, tự thử địa chỉ LAN/Tailscale đã xác thực khi đổi mạng.

Dùng từ xa: cài và đăng nhập Tailscale trên PC và điện thoại, rồi chạy `Enable-Phone.cmd` trên PC. Khi kết nối từ xa lần đầu có thể nhập URL được helper hiển thị. Tailscale không chuyển tiếp mDNS nên việc tìm PC tự động hoạt động trong LAN. Sau khi ghép qua LAN, app nhớ địa chỉ Tailscale được PC cung cấp. Không cần ghép lại khi chuyển đường kết nối; phiên xác thực có thời hạn bảy ngày.

Backend mặc định nghe loopback và các interface mạng riêng, với xác thực thiết bị cho dữ liệu từ xa. Helper tạo Tailscale Serve riêng tư, không dùng public Funnel. PC và Cockpit cần tiếp tục chạy. Android không có dịch vụ push nền khi ứng dụng bị đóng.

## Desktop và pet

Đóng cửa sổ sẽ ẩn xuống system tray, giữ tác vụ chạy. Menu tray có **Mở Codex Cockpit**, **Hiện pet**, **Thoát**. Bật **Khởi động cùng Windows** trong Cài đặt để khởi động dưới tray khi đăng nhập; mặc định tùy chọn này tắt.

Pet nổi trên desktop: kéo để di chuyển, chọn nhân vật/kích thước, ẩn/hiện và giảm chuyển động. Thanh icon có chat nhanh và khay hoạt động; chọn một chat để mở đúng hội thoại. Trạng thái ưu tiên cần trả lời, lỗi, hoàn tất chưa đọc, đang chạy. Chuông chỉ đếm thông báo chưa đọc; các phiên đang chạy vẫn nằm trong khay hoạt động. Bong bóng báo sự kiện mới có thể bấm để mở đúng phiên. Lựa chọn nhân vật dùng lưới ảnh; menu bấm phải dùng giao diện tối gọn. Chat nhanh dùng một thư mục riêng ngoài dự án.

Bộ **Người Tuất Vươn Lên** gồm 36 sticker được cung cấp từ [ChoDiLen](https://t.me/addstickers/ChoDiLen). Ảnh gốc tĩnh được tạo chuyển động bằng vị trí, tỉ lệ và góc xoay, gồm lấy đà, nhảy, tiếp đất và xoay giả 3D với lật ảnh ở 75 độ, không đổi nhân vật theo từng trạng thái. Xem nguồn và hash trong `app/pets/ChoDiLen/`. Phần hình ảnh không thuộc giấy phép mã nguồn của ứng dụng.

Pet dùng cửa sổ Win32 riêng, không thêm WebView. Cache frame giới hạn 8 MiB, tối đa 24 fps; ẩn thì ngừng timer. Ứng dụng hỗ trợ cả atlas pet Codex `pet.json`.

Mục **Tất cả phiên** hiển thị lưới thẻ hội thoại; tải thêm thẻ sớm khi cuộn, cùng bộ lọc và chọn mật độ. Bấm một thẻ để mở hội thoại bình thường.

## Hội thoại và tài khoản

Ứng dụng mở ở **Tất cả phiên**. Thẻ giữ preview hai tin gần nhất; chat đã xem có cache, tải phần mới nhất trước và nạp lịch sử cũ khi cuộn. Agent con giữ đúng ID và tên, log không có hội thoại được tách riêng; phiên probe chỉ bị loại khỏi danh sách làm việc khi đã xác minh nguồn tạo.

**Chat mới** mở ngay ô nhập. Tên lấy từ tin đầu tiên; thư mục là tùy chọn, có hộp chọn thư mục Windows. Enter gửi, Shift+Enter xuống dòng; bộ gõ đang ghép chữ không gửi nhầm. Trạng thái gửi, chờ phản hồi và thực hiện công cụ hiển thị ngay trong hội thoại.

Tài khoản có Bảng, Danh sách, Thẻ, mật độ và sắp xếp riêng. Bộ lọc tài khoản/workspace/gói kết hợp được; trang tài khoản còn lọc đăng nhập và hạn mức. Bộ lọc hội thoại và tài khoản được lưu độc lập.

Pet nghỉ nhẹ khi rảnh, phản ứng một lượt khi có sự kiện. Bong bóng thoại nằm trên đầu, có đuôi trỏ và đi theo pet khi kéo; thanh công cụ vẫn hiện độc lập phía dưới; tự đổi vị trí khi sát mép màn hình. Menu chỉ có Ẩn pet; chọn Hiện pet từ tray để mở lại.

## Cập nhật và phạm vi điều khiển

Cài đặt có kiểm tra phiên bản GitHub, thông báo có bản mới và tải ZIP/APK đúng nền tảng. Cập nhật thủ công: thoát Cockpit rồi thay bộ Windows; Android cài APK mới bằng cùng khóa ký, giữ dữ liệu.

Mở một chat để Cockpit tự kiểm tra và kết nối nền; ô nhập hiện ngay khi chat hỗ trợ gửi. Không có bước bấm kết nối thủ công:

- **Codex Desktop:** gửi nguyên văn qua kết nối app-tools đã xác minh. Bản Desktop hiện tại chưa công bố lệnh trả lời câu hỏi/duyệt qua kết nối này. Cần bridge registry từ plugin Claude–Codex Bridge hoặc endpoint do Desktop truyền trong môi trường.
- **CLI đang chạy dùng chung daemon:** mở chat là Cockpit kết nối nền vào đúng phiên để nhận câu hỏi và yêu cầu duyệt. Không tự bật daemon hoặc bắt đầu lượt làm việc mới.
- **CLI đã dừng:** nếu phiên không còn được ứng dụng khác giữ, Cockpit mở lại đúng ngữ cảnh để bạn tiếp tục. Mở chat không tự gửi tin hoặc chạy model.
- **CLI độc lập:** gửi tin nhắn thường vào hàng đợi; biên nhận chỉ xác nhận đã xếp hàng, không xác nhận phiên đã xử lý. Chưa có trả lời/Accept native trên đường hàng đợi.
- **Chat tạo trong Cockpit:** gửi, trả lời câu hỏi và duyệt yêu cầu theo kết nối controller sở hữu.

Mỗi thao tác có UUID và biên nhận lưu đĩa; mất kết nối khi gửi không gây tự gửi lại. Yêu cầu duyệt phải còn chờ và thuộc đúng chat/kết nối. Xem [giới hạn Desktop](docs/external-desktop-integration.md).

Khi chưa cấu hình relay, chat Desktop hỗ trợ gửi tin; câu hỏi và yêu cầu duyệt xử lý tại Codex Desktop. Khi có relay, Cockpit nhận đúng yêu cầu gốc và chỉ gửi đáp án hoặc quyết định bạn đã chọn.

Relay nhận yêu cầu trực tiếp từ Desktop đang ở giai đoạn thử nghiệm và mặc định tắt. Windows ZIP kèm helper trong `desktop-relay/` và [hướng dẫn kiểm tra, kích hoạt](docs/desktop-relay-stage.md). Bản phát hành không tự sửa cấu hình hay khởi động lại Codex Desktop. Khi relay đã được cấu hình và Desktop mở lại, Cockpit hiển thị câu hỏi/yêu cầu thật để bạn trả lời; mở từng chat không cần thao tác kết nối.

## Build và kiểm tra

Windows: Python 3.11 x64, chạy `./scripts/build-windows.ps1`. Script cài dependency đã pin trong `.build-env`, đóng gói Python, kiểm tra backend rỗng, WebView2 native và mDNS, rồi xuất ZIP cùng SHA-256.

Source: `.build-env/Scripts/python.exe app/main.py`; backend: thêm `--backend --port 8765`. Tests Python nằm trong `tests/`; UI: `npm ci`, `npm test`. Android: xem [android/README.md](android/README.md), khóa ký giữ ngoài repository.

Third-party notices nằm trong thư mục `_internal/licenses` của bản Windows. WebView2 và Codex là sản phẩm riêng. Đây là dự án độc lập của RiseOn, không phải ứng dụng chính thức của OpenAI.
