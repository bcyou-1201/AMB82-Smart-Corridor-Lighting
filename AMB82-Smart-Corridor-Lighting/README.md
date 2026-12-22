# 第五組　模型走廊五段式智慧照明 Part 3

以 AM312 偵測行人移動，以 BH1750 量測照度。AMB82 MINI 控制五顆綠色 LED，並透過 MQTT 或 USB 將資料傳至 Python 網頁服務。

## 實驗室走道示範

[evidence/demo_hardware.csv](evidence/demo_hardware.csv) 收錄 2026 年 12 月 22 日 17:45:41 至 17:47:07（臺灣時間）拍攝時段的硬體資料。下表摘錄三個代表性讀值，網頁照度顯示至小數一位。

| 場景 | 照度 (lux) | LED 顆數 | 板端決策 |
| --- | ---: | ---: | --- |
| 一般照明 | 36.7 | 2 | AI |
| 降低室內照明 | 11.7 | 4 | AI |
| 充足照明，有人經過 | 121.7 | 0 | LOCAL |

received_at 為電腦接收時間（Unix 秒），uptime_ms 為板端開機毫秒數。pir 表示取樣時的數位移動訊號，led_count 表示板端實際輸出，ai_count 為模型建議。10 秒移動保留期內，pir 為 0 時燈仍可能亮著。

## 接線與燒錄

斷電接線。感測器使用 VDD33、GND，AM312 OUT 接 5，BH1750 SDA 接 12、SCL 接 13，位址 0x23。五路輸出 4、6、7、8、16 分別串接限流電阻和 LED，陰極共地。

Arduino IDE 安裝 Realtek AmebaPro2，選 AMB82-MINI。編譯環境為 4.0.9-build20250805，使用套件內建 Wire、WiFi、PubSubClient、FreeRTOS。開啟 firmware/CorridorLight/CorridorLight.ino。
USB 模式可使用預設範本。板端 MQTT 請先在同目錄複製 Config.example.h 為 Config.h，填入 Wi-Fi 設定。Config.h 只放在本機，不要上傳。公開測試 broker 只用於課堂展示，請勿傳送個資。更換 MQTT_ROOT 時需同步指定 server/app.py 的 --topic。

按住 UART_DOWNLOAD，按放 RESET，再放開 UART_DOWNLOAD，選擇序列埠並上傳。完成後按 RESET，暖機 60 秒。USB 序列輸出 115200 baud。

## 執行網頁

Windows 安裝 Python 3.11 與 py 啟動器，於本目錄 PowerShell 擇一執行。首次執行會建立 .venv 並依 requirements.txt 安裝 paho-mqtt 2.1.0、pyserial 3.5。

- USB 實機先關閉 Arduino Serial Monitor，再執行 .\launch_dashboard.ps1 -SerialPort COM5（依裝置修改埠號）。
- 板端 Wi-Fi MQTT 模式執行 .\launch_dashboard.ps1
- 模擬使用 .\launch_dashboard.ps1 -Simulate，需能連上測試 broker，模擬略過暖機。

開啟 http://127.0.0.1:8765 。一次僅啟動一個服務，Ctrl+C 停止。USB 資料寫入 server/data/serial_hardware.csv。若無法連線，確認埠號與是否有其他程式占用。USB 畫面可直接顯示板端資料，電腦連上 MQTT 不代表板端也已連線。

## 控制與測試

感測器每 250 ms 更新，近 10 秒曾有 HIGH 才允許照明。照度區間由 0、10、20、30、40、50 lux 起，依序為 5、4、3、2、1、0 顆。輸出切換後維持 5000 ms，不累積中途變化。無移動逾時或讀值無效可提前熄燈。計時常數 LEVEL_HOLD_MS 位於 LightControl.h。

- tests/hold.cpp 直接測試韌體控制類別。可用 C++14 編譯器執行 g++ -std=c++14 tests/hold.cpp -o hold.exe 後執行 .\hold.exe，傳回值 0 表示各案例符合預期。
- .\.venv\Scripts\python.exe tests/sim_hold.py 使用虛擬時鐘離線測試模擬器。
- .\.venv\Scripts\python.exe tests/check_system.py 另行啟動 8876 埠並傳送合成資料至公開 MQTT 測試站，需網路。
- evidence/part2_hardware.csv 為原版的 718 筆暖機後實機紀錄。evidence/hold_cases.csv 為新版控制程式測試案例，時間從測試開始計算。
- 模型由 server/model.py 建立。資料來源與分割結果見 server/model_metrics.json。模型一致率僅對照規則標籤。

