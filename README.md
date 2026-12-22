# AI 智慧設備與網路異常告警系統 | AI Smart NOC

智慧物聯網系統設計與實作期末專案 · 賴冠霖 · N97141433

一台 Raspberry Pi 加 LED、蜂鳴器，模擬小型電信網路維運中心。以 Flask 提供區域網路 Dashboard，psutil 蒐集真實 CPU 溫度（若系統提供）、使用率、記憶體、磁碟；ICMP Ping 監控指定 IPv4；SQLite 儲存資料與告警轉換；Gemini Function Calling 根據唯讀工具提供分析與檢查建議。**不需要 DHT11、超音波、攝影機或第二台樹莓派。**

## 快速安裝（Raspberry Pi）

先將本壓縮檔傳到 Pi，在 Terminal 執行：

```bash
cd ~
unzip AI_Smart_NOC_N97141433.zip
cd AI-Smart-NOC
python3 -m venv --system-site-packages venv
source venv/bin/activate
python -m pip install -r requirements.txt
cp -n .env.example .env
nano .env
```

在 .env 設定自己的 APP_PASSWORD（建議至少 12 字元、不可與其他服務共用），可沿用 Lab10 的 GEMINI_API_KEY。初次啟動不填 APP_PASSWORD 時會生成臨時亂數密碼並於終端機顯示；每次重啟可能不同。不要將密碼或 API Key 放入錄影、GitHub 或公開截圖。

- HOST=0.0.0.0：同一可信任區域網路的筆電可開啟網頁。不要對 Internet 開放或轉發連接埠。若只需本機操作，改成 HOST=127.0.0.1。HTTP Basic 登入不是加密傳輸；正式部署須使用 HTTPS、安全憑證及正式伺服器。本專案僅課堂原型。
- PORT=8080：可自訂。若與其他程式衝突，選擇其他未使用連接埠。
- APP_USER=admin：登入名稱。
- GPIO_MODE=simulate：預設，先驗證網頁與程式。實際接妥原有 Lab3 電路後改為 hardware，重啟。若硬體初始化失敗，面板會標示模擬模式及原因。
- LED_PIN=11、BUZZER_PIN=12：BOARD 實體編號，同 Lab3 電路。LED 需沿用原先的限流電阻與 GND 接線，蜂鳴器沿用原先的相容驅動電路；請斷電後接線，不能將 5V 訊號直接接 GPIO。
- GEMINI_MODEL=gemini-3.5-flash-lite：沿用課程成功測試的模型；如你的帳戶不支援可改成可用的模型。AI 失敗不影響監控。
- MONITOR_INTERVAL=5：輪詢約每五秒，Ping 最多三秒，實際週期依執行時間。

如果 Google GenAI 依賴套件下載失敗，可以先安裝核心套件 `python -m pip install -r requirements-core.txt`；網頁與監控不用 AI 金鑰就能測試。之後再安裝 `python -m pip install google-genai`。

檢查 Pi 是否有 ping 及 GPIO 套件：

```bash
command -v ping
ping -c 1 127.0.0.1
python -c "import psutil, flask; print('OK')"
```

若 ping 缺少，在網路正常時安裝 Raspberry Pi OS 的套件：

```bash
sudo apt install iputils-ping
```

如 GPIO 不可使用，先確認原本 Lab10 環境的 RPi.GPIO，相容 Pi 型號時使用相同系統套件（例如 Pi 5 系統的 rpi-lgpio 相容套件），不要混裝互相衝突的 GPIO backend。

啟動：

```bash
python app.py
```

在 Windows 瀏覽器輸入 `http://192.168.137.161:8080`（以上是之前實驗用的 Pi IP；若已改變，用 `hostname -I` 確認）。登入帳號 admin、密碼為 .env 設定值或終端機顯示的臨時密碼。Ctrl+C 可停止服務及清理 GPIO。

## 使用方式

1. 監控總覽：顯示目前設備實際數值、更新時間、歷史曲線。CPU 溫度不是環境溫度；如果感測器檔不存在，顯示「無資料」。
2. 網路設備：預設 Loopback 127.0.0.1；可自行加入筆電（如 192.168.137.1）或其他有權監控的設備 IPv4。最多 8 筆。網域、Shell 指令皆拒絕，不會掃描網段。某些主機會阻擋 ICMP，因此 Ping 無回應只代表無回應，不能確定主機故障。
3. 告警輸出：可點選模擬斷線（嚴重）或模擬高溫（警告）。展示告警有清楚標籤、獨立紀錄、45 秒自動結束；**不會修改真實溫度、CPU、Ping 或歷史量測數值**。實體模式時，展示也會真的控制 LED/蜂鳴器。
4. 靜音：人工按鈕暫時靜音 120 秒，不解除告警；可手動取消靜音。
5. 事件紀錄：告警開始、等級改變、結束原因與持續時間；同等級持續告警不重複新增事件。設備移除會以移除原因結束相關事件。CSV 使用 UTF-8 BOM，可用 Excel 開啟。時間資料庫以 UTC 儲存，網頁轉換為台灣時間。
6. AI 助理：輸入問題，查看實際工具呼叫紀錄；若無金鑰會明確提示，不假冒 Gemini。每次問題以新對話處理，避免引用舊資料。只提供唯讀工具，不允許 AI 直接控制 GPIO、執行指令或修改設定。設備名稱與資料會傳送至 Gemini，請使用自製示範資料，不要填入公司敏感設備名稱或 IP。

## 告警規則（課堂示範門檻，可在 monitor.py 改）

| 指標 | 警告 | 嚴重 |
|---|---|---|
| CPU 溫度 | ≥65°C | ≥75°C |
| CPU 使用率 | ≥80% | ≥95% |
| RAM 使用率 | ≥80% | ≥95% |
| 磁碟使用率 | ≥80% | ≥95% |
| Ping 延遲 | ≥150 ms | — |
| Ping 無回應 | 前兩次待確認、不新增斷線告警 | 連續 3 次無回應 |

門檻是本專案的展示設定，並非設備實際安全標準。恢復為正常判斷時，自動結束相對應的告警；若量測失敗會保留既有告警，並標示無資料，不假裝恢復。缺少真實資料時總體狀態顯示待確認。網路高延遲與系統數值目前使用單次判斷，未加入遲滯／移動平均。

| 告警級別 | LED | 蜂鳴器 |
|---|---|---|
| 正常 | 常亮 | 靜音 |
| 無資料／待確認 | 熄滅 | 靜音 |
| 警告 | 慢閃 | 新告警兩個短音 |
| 嚴重 | 快閃 | 每 8 秒短鳴兩聲，最多 60 秒（事件變更可重新觸發） |

## 檔案架構

```
AI-Smart-NOC/
├── app.py                # Flask 路由、帳號驗證、API
├── monitor.py            # 採樣、Ping、告警規則、展示
├── storage.py            # SQLite、告警生命週期、資料保留
├── hardware.py           # GPIO 與蜂鳴器控制
├── assistant_service.py  # Gemini 唯讀 Function Calling
├── templates/index.html  # Dashboard
├── static/               # CSS＋JS＋Canvas 趨勢圖（不依賴 CDN）
├── tests/test_noc.py     # 後端自動測試
├── requirements.txt / requirements-core.txt
├── .env.example
├── .gitignore
└── README.md
```

執行期間自動建立 data/monitor.sqlite3。資料以最近七天為保存目標，每小時清理舊量測及已結束事件；作用中告警保留。圖表最多顯示 720 筆，CSV 最多匯出 10,000 筆量測或 5,000 筆事件。正式環境需設定更完善的保留、備份、權限與服務管理。

## 驗證與 Demo 影片建議（約 3～5 分鐘）

1. 展示 Pi、LED、蜂鳴器及連線到同網路的筆電。確認網頁右上角時間持續更新、告警輸出顯示「實體 GPIO」。
2. 展示實際 CPU 等監控數值，新增自己筆電的 IP，說明網路 Ping 結果。
3. 按下「模擬斷線」展示 LED 快閃、蜂鳴器短鳴、告警事件；頁面明確顯示展示模式。
4. 使用「靜音」並清除展示，展示事件的恢復／結束時間與持續時間。
5. 按下「模擬高溫」觀察慢閃，再清除展示。不要加熱 Pi 硬體。
6. 詢問 AI：「目前有什麼異常？請分析並提出檢查建議。」展示實際 Gemini 工具呼叫。若遇到額度或服務問題，保留真實錯誤，等可用再補錄；不能用假造的回覆。
7. 匯出告警 CSV，展示歷史資料。錄影只顯示必要資訊、不得露出 API Key 或密碼。

自動測試（模擬 GPIO 與注入測試資料，不需實體設備或 API Key）：

```bash
python -m unittest discover -s tests -v
```

## GitHub 繳交

建議在 GitHub 建立空白 Repo：AI-Smart-NOC，將本資料夾作為獨立專案。Repo 若為 Private，記得邀請助教 AuricTW 作為 collaborator。先確認 .env 和 data/ 被忽略；提交前檢查暫存檔：

```bash
git init -b main
git check-ignore .env data/monitor.sqlite3
git add app.py monitor.py storage.py hardware.py assistant_service.py templates static tests requirements.txt requirements-core.txt .env.example .gitignore README.md
git diff --cached --name-only
git commit -m "Add AI Smart NOC final project"
git remote add origin https://github.com/mickeyLai85/AI-Smart-NOC.git
git push -u origin main
```

務必先建立這個 Repo；若 GitHub 帳號或 Repo 名稱不同，修改 remote。Demo 影片及至少 2 頁技術報告於 Moodle 依課程規定繳交。報告須以自己實際完成的量測和實體展示結果撰寫。

## 限制

僅供單一 Raspberry Pi、可信任 LAN 上的課程原型使用；Flask 開發伺服器不適合正式部署。物理 GPIO、Gemini 實際呼叫、Raspberry Pi OS 的 ICMP 權限及網頁真實資料須在 Pi 上驗證，不是電信正式監管或人身安全告警系統。模型答案只是分析及待查建議，不能取代人工確認。

### 本版開發驗證

- 11 項 Python 自動測試通過（包含無金鑰行為及 Gemini 唯讀工具配置的 mock 測試）。
- 在開發環境以 Chromium 載入網頁、測試桌面與手機版、新增監控 IP、展示斷線、靜音、清除展示、事件篩選、無 API Key 提示及 CSV 下載。使用注入的測試量測，不是 Pi 的實測數據。
- Gemini SDK 工具配置可在開發環境初始化，尚未使用真實 API Key 連線。
