# Podcast 技術說明

[使用指南](usage.md#podcast) · [主機服務設定](getting-started.md#本機-podcast-provider) · [收聽計量](learning.md#podcast-收聽進度) · [測試](testing.md#podcast-現行驗證範圍) · [已知限制](limitations.md#podcast)

## 取材與分集

建立時固定教材版本、選取概念、單人或雙人形式，以及是否同時製作影片。選材、逐字稿及分集影音依帳號保存。教材更新後，既有節目仍使用建立時的來源。各集優先保留完整概念及原有 Relation／Evidence 的連續性，再考慮集數與容量平衡。

Podcast 依選定概念及關係規劃分集，透過同一索引取得各集引用與同頁鄰接脈絡。原文區塊只放一次，來源編號連回所選概念；與原文完全相同的重點不再重複放入提示，獨立摘要則保留。必要原文全部保留後，再以剩餘容量補鄰接內容；非連續片段明示缺口。不掃描整份教材作每集 context，不因容量不足截斷必要引用或更動既有腳本。

分集保留完整重點，以每集至多 32 個來源重點、8,000 個原文估算 token、10,000 個來源與脈絡合計估算 token 規劃。單一重點的必要原文仍無法容納時，回報 `PODCAST_SOURCE_TOO_LARGE`。教材索引建立成功不代表任意概念選取都能生成 Podcast；模型品質仍須檢查實際講稿與引用。已保存的分集維持原樣。

## 講稿及來源核對

講稿、核對與分鏡和教材分析共用 [Gemma 文字入口](architecture.md#模型連線)，由後端依 runtime lock 連上 vLLM。新稿為 `podcast-script/v2`：`segments` 是 teaching beats，一個 beat 可整合多個相關 claim，同 claim 也可跨 beat 延續。模型每句只輸出 `speaker`、`text` 與 `source_indices`；程式核對編號範圍，依重點帶入該 claim 全部的 `evidence_ids`，保存的 turn 文字 parts 引用 episode 的 `source_index` 與所屬 `evidence_ids`，朗讀 `text` 由 parts 串接並核對一致；不能以 claim ID 合併不同來源位置。生成提示要求正文引用並講解全部選定來源，逐段核對會檢查此要求。不符的段落重寫後仍未通過時會略過，其餘合格段落可發布。KS／claims／Evidence 仍是內容依據。頁面 context 只補原引用的表格標題或主語，不能加入 claim 外的知識。

講稿依來源內容量使用同一套整集字數與 beat 上限；雙人只增加交接所需的 turn 空間，不額外放大字數。英文按詞估量，同一長段被多個 claim 引用時只計一次篇幅預算。篇幅容量包含具體推演、例子與自然問答。生成提示提供完整教學的參考字數／時長，驗收不以湊滿字數為準，上限也不是最低篇幅。新稿保存前由 backend 再檢查統一預算，已保存的 v2 講稿不重新套用。建立 API 不接收 `mode`，列表與詳情也不回傳 Quick／Full；舊的 `podcasts.mode` 欄位由 migration 0034 移除，不搬移或重製既有產物。

超出容量直接判定講稿無效；短附和、重述、確認問句與輪替不做風格否決。

寫稿與核對只取得已引用的原始區塊、必要符號定義及孤立數值同欄上方的短標題，供欄位消歧義；不能因能讀到同頁其他段落，就擴寫未選的機制。表格標題、合理同義改述與直接整合可以使用；新增技術條件、保證或錯誤數值由逐段核對退回。

講稿採節目形式（`source-script/v17`）：開場引子＋本集路線、段落串場，結尾 3～5 點回顧；宣告點數與逐輪編號由程式核對，每個有來源的回顧項目各用一輪，不一致沿用逐段重寫，重寫仍錯只略過該收尾；並依下一集的概念名稱預告；系列最後一集不預告。雙人時 host 帶節奏（開場、串場、生活例子、替聽眾整理、收尾），guest 深入說明，兩人都懂內容，一起為聽眾講解，不是逐點一問一答；單人由一位主持人講完整集，套用相同結構。數字與公式口語只講做什麼、為什麼與結果並保留關鍵數字，需要的解釋直接說清楚，不引導聽眾看畫面或點擊介面；口頭回顧仍可說「本集重點」。prompt 禁止補來源沒有的邊界／等號條件、替未標示的數值加標籤、跨範例混用數值，來源互相矛盾的數字不念。生成後由 backend 以同一文字模型逐段對照引用原文再核對一次（見[測試](testing.md#podcast-現行驗證範圍)）：不符只重生該段並重核，仍不符只略過該段；仍有通過的段落就照常發布。沒有任何可保留段落時以 `PODCAST_SCRIPT_NEEDS_REVIEW` 失敗，可接續重試。開場與收尾的省略不計入重點統計。每集先呼叫一次生成，每段核對一次，需重生時再呼叫重生及核對。若重寫刪了必要引用，程式會直接退回，省去第二次核對呼叫。

建立 Podcast 時從 `podcasts.HOST_PAIRS` 抽一組主持人名字存入每集 `hosts`（host 對應女聲 host.wav、guest 對應男聲 guest.wav，單人只存 host），同系列各集相同；worker 生成講稿時帶入 `hosts` 與 `series`（集數、總集數、下一集概念名稱）。主持人只在「我是某某」的自我介紹說出自己的名字，其餘自稱用「我」，可以叫對方的名字；以名字自稱的台詞由逐段核對列為不符並重寫該段；重寫後只剩自稱時照常發布，只在工作日誌記位置。整集仍以 9600 字、12 個 beat 為上限，開場與收尾也算在內；模型輸出的每個 beat 至多 12 輪，與語音合成的上限一致。

核對只收到本段台詞、引用原文及必要同頁脈絡，並逐項核對技術字面值、否定、條件、等號邊界、方法與結果。程式把未被正文引用的重點分配給最後引用同一概念的正文段落，若該概念完全未講到則交由最後一個正文段落重寫。無引用的開場、串場與收尾只作節目引導，出現教材事實即不符。只有回顧宣告點數的段落才核對點數及逐輪編號。核對回應缺項或位置不合法時回 `SEMANTIC_GENERATION_FAILED`。核對提示由 runtime lock 的 `podcast_script_review`（`podcast-script-review/v2`）封存。程式與 lock 不一致時記 `PODCAST_REVIEW_CONTRACT_INVALID`，節目顯示 `PODCAST_PROVIDER_FAILED`。

略過的段落在 `episode.omitted_content` 保存原段號、選定的 `claim_ids` 與 `source_check_failed`，未核對台詞不保存。逐字稿與本集重點顯示略過提示。核對結果不加入講稿，只在 backend 的 `podcast_script_review` 日誌記模型呼叫次數與台詞位置或來源編號。既有講稿與 hash 保持原樣。

## 配音、停頓與音訊產物

語音在本機執行 CosyVoice 3（`FunAudioLLM/Fun-CosyVoice3-0.5B-2512`）官方 RL 權重，輸出 24 kHz PCM WAV。Podcast 沿用原 host／guest 參考錄音與固定角色 seed，採用已選定的 V／W `inference_instruct2` 台灣華語指令。`spoken-input/v15` 把同一句的中文、英文與縮寫一起合成，語言切換時維持同一種聲音生成模式；英文冠詞 a 保留，縮寫依通用字母名稱處理，千分位與毫秒先正規化。MB／Mb 仍區分 megabytes／megabits，速率讀 per second。原講稿、來源與引用不改；未知識別符、byte／bit 與其他術語仍須真實聽評。Podcast 與語音問答共用的文字前處理會把可辨識的英文複合詞連字號當作詞間分隔；代碼、縮寫與數值的符號仍保留。明確公式 `QK^T`、`√d_k` 轉成口語；加號、等號、右箭頭分別讀加、等於、到。數值分數按分母／分子讀，資訊速率仍讀 per second；只有「二選一」明示的斜線選項讀或，其他協定、比值與路徑不猜語意。頓號、分號、冒號與括號轉成逗號停頓；程式碼及路徑保留符號。RAG、DDPM 使用明列的逐字母念法。

Podcast 在 `ops/podcast/synthesize.py` 接收模型的已知句子邊界，交給 `ops/podcast/dialogue_audio_repair.py` 處理。句首孤立非週期脈衝只在符合保護條件時移除，短有聲字詞及緊接母音的子音保留；10／20ms 淡入淡出消除硬接點。語速依中文發音量及 CMU 英文音節與實際音訊估計，小幅拉近偏離本集長句中位數的部分，保留音高；短語氣詞及未知發音不調速。句界停頓採 `dynamic-pauses/v2`（`pause_seconds`），扣除音訊本身的安靜區，不疊加靜音。規則不依賴特定字句、來源 ID 或時間點。

新語音使用 `dynamic-pauses/v2`（規則見 `ops/podcast/dialogue_audio_repair.py` 的 `pause_seconds`）：換段 1100ms；同一人以逗號續講 220ms、分號 350ms；換人前的簡短接話 350ms；6 字以內短句續講 250ms；問句與一般換人 650ms；20 字以上長句 850ms，其餘句尾 550ms。字數依原講稿的文字與數字計算，縮寫與數值的朗讀展開不改變分類；符合一個條件就選定停頓，不疊加，現有片段兩端靜音計入目標。既有影音不改時間軸，新建節目以新音訊重新對齊字幕及影片。

最終 WAV 由 `ops/podcast/audio_mastering.py` 以兩階段 FFmpeg loudnorm 處理，目標 −19 LUFS／−2 dBTP。量測值記錄於處理結果，偏離目標的小幅差異不阻止發布。音訊 provider 身分含 `rl-reference-vw;spoken-input/v15;dynamic-pauses/v2;podcast-mastering/v1`。失敗不發布部分音訊，字幕與畫面對齊以最終 WAV 為準。舊音訊保留，須新建節目才使用現行配音規則。小幫手共用前處理、原 host 聲線、停頓與音量處理。

provider 交回的 24 kHz PCM WAV 由後端無損壓成 FLAC 存入私人 artifact store。`riff` foreign metadata 保留 WAV 標頭，可還原原始 WAV。分集 `audio.sha256` 保存原 WAV 的雜湊，對齊與影片仍使用還原後的 WAV。既有 WAV 可用[維護轉檔指令](deployment.md#podcast-音訊-wav-轉-flac)處理。

## 工作、重試與發布

Podcast 由單一協調 worker 持有整份租約；`STUDYDY_PODCAST_WORKERS`（預設 1）控制同份 Podcast 各集製作，以及各集第一輪段落核對的並行數。文字請求共用同一數量的槽，不因集數與段落兩層並行相乘。各集完成即保存，整批結束才釋放租約；中斷後從未完成的步驟接續。前段修正影響後段核對依據時，後段會重新核對。語音生成使用 provider 的 GPU 鎖，子程序結束時釋放。

影片由 `STUDYDY_VIDEO_WORKERS`（預設 1）條 worker 領取，同時渲染的集數不超過此數，可跨 Podcast 或同份 Podcast 的不同集；provider.env 須設相同值，provider 的影片槽數依此設定。

建立 Podcast 及單集影片真正排入或重排時，依每集估值檢查[帳號空間](materials.md#帳號空間)。手動重試整份 Podcast 時，已完成音訊的節目只計本次重排的影片。失敗或取消的節目會合計尚無音訊的集數、這些集數選配且尚未排入的影片，以及本次重排的既有影片。同集影片只算一次。額度不足時維持原狀態。背景程序接續已排入的工作時沿用原先核准的額度檢查。

列表及詳情 generation.steps 按集提供 script／audio／alignment／video；未選影片且無影片工作時不列 video。狀態依真實工作列與 provider 鎖投影，待領取與等待共用鎖為 queued，已取得鎖才 running；無法讀取 provider 時不猜正在配音。分鏡維持 Podcast 全部音訊 ready 才可領取。started_at 與 elapsed_seconds 是實際領取至完成（含等待）的時間，舊資料沒有時間就 null；鎖不保證 FIFO，queue_ahead 維持 null。

Podcast 的講稿、音訊、字幕與影片工作會將工作 ID／本次 lease 傳給 provider。介面的「取消並刪除」與刪除使用相同流程：停止整份 Podcast，刪除所有分集的講稿、音訊與影片，原教材保留，不留下暫停項目。worker 會通知 `/jobs/cancel`，provider 會中斷等候資源鎖的請求並終止整個子程序群組。清單與播放器另外呈現影片及字幕工作。整份節目所有分集的音訊與所需影片都完成後，介面才開放播放。已單獨刪除的影片不再計入，與未勾選影片的分集同樣使用音訊播放器。失敗重試使用新 lease，舊取消訊號不會停止新工作。Podcast 音訊連線建立後不設固定等待期限，工作租約在 worker 存活時續期；15 分鐘租約只用來回收失聯 worker，不是生成時間上限。遠端模型服務已受理的請求不一定能撤銷計費。

Provider 將工作 ID、分集索引、操作、耗時、固定原因碼與例外類型寫入本機 `data/podcast/job-events.jsonl`，每份最多 1 MiB，輪替保留兩份備份。不記錄教材、講稿台詞、核對理由、工作 token、憑證或例外原文。

## 對齊、時間軸與字幕

同步場景共用本機 Whisper，對齊原講稿與實際 WAV 的詞時間點；拼音只用於處理 ASR 同音字，不改寫顯示文字或引用。`source-scenes/v2` 用長連續語句確認段落身分，再以同段匹配詞的實測時間建立可回查錨點，不按字數猜測時間；依賴見 `ops/podcast/stt-requirements.txt`。[基礎 migration](../backend/migrations/0005_cards_and_media.sql) 的每集同步資料綁定講稿及音訊 hash，刪除 Podcast 時清除場景，晚到結果不得復活；對齊失敗不改掉已完成的原音訊。

`GET /v1/podcasts/{id}/episodes/{index}/timeline` 將已完成的語音對齊投影為 `podcast-transcript-timeline/v1`。
以秒表示段落 `start/end`（起點含、終點不含），保留原文、發言角色、claim／Evidence、來源連結、音訊及講稿 hash。
`granularity=segment` 表示只核對段落時間，`turns` 內沒有推估的發言或逐字時間。尚未對齊回 409，必須先沿用同步畫面準備流程完成對齊。
已完成影片的集數優先讀取影片保存的時間軸，API 回傳 `granularity=script_cue`，依講稿的解說單位提供時間。
每個新片段以 `source_refs` 保留原 beat／發言索引與 Unicode 字元範圍（start 含、end 不含），從文字交集推導 claim／Evidence，不把整個 beat 的來源塞給每個 cue。拼回各發言須逐字等於原稿。短提問與回答可共用一個 cue，但仍分別保存 speaker，不額外推算逐角色切換時間。音訊或講稿 hash 改變、時間不符語音錨點均拒絕讀取，不沿用過期切分。
同一路徑的 `/subtitles` 提供 WebVTT，兩個端點都沿用原 Podcast 權限與私人快取政策。新對齊另保存 `caption_alignment`：以原 turn、標點和同一次 Whisper 的詞時間產生較短讀句，逐字拼回仍等於原稿；多個片段共用 ASR 時間時合併，不在詞內插值。timeline 的 `segments` 繼續負責來源和 seek，字幕使用獨立的 `captions`，不切碎 teaching scope。未保存細字幕錨點的舊產物沿用原 VTT，不自動重跑模型或改寫 manifest。時間軸使用已保存的對齊資料，不改寫原講稿；完成影片時優先讀取影片綁定的時間軸。

建立時勾選影片的 Podcast，每集新音訊完成後自動排入影片佇列；沒勾選就只有音訊。現行講稿不論是否勾選影片，都自動排入 beat alignment 工作提供 timeline／字幕，不必等 MP4。影片失敗可重試，處理中可取消並刪除整份 Podcast；影片失敗時仍保留原音訊。每集已完成的影片可單獨刪除（`DELETE /v1/podcasts/{id}/episodes/{i}/video`）：只刪影片 artifact 與檔案，影片列改為 `removed` 並保留 manifest，音訊、時間軸與收聽進度不變，也不會被接續生成重建。
音訊與影片都可在介面閱讀逐字稿。影片提供章節跳轉與播放器字幕開關。純音訊的對齊完成後，API 同樣提供 JSON 時間軸與 WebVTT，沿用 Podcast 的帳號權限；音訊播放器不顯示字幕開關。

影片對齊不設固定字數門檻。完整匹配沿用整體順序；部分匹配需能區分原稿與辨識中的位置。錨點仍逐字對回原稿，所有起點取自實際 ASR 詞時間，拒絕空白、倒序或越界的時間。共用詞時間的片段可以合併後重新核對，不按字數猜時間。字幕優先切成較短讀句；細字幕無法可靠切分時，沿用已驗證的教學段落時間，以 paragraph-captions/v1 記錄，不讓細字幕失敗阻止整集影片。主段落對齊失敗仍不發布影片，音訊不重製。

## 分鏡與影片

[基礎 migration](../backend/migrations/0005_cards_and_media.sql) 建立影片工作、來源指紋及 artifact 關係。影片只在來源仍一致、版面及來源核對通過且 artifact 寫入成功後標記完成；取消、刪除或過期工作的晚到結果不會發布。

影片分兩段呼叫主機 provider：`/video`（`stage=prepare`）由 `ops/podcast/video_service.py` 以 beat／turn／part 與標點決定 teaching cues，再由本機 Whisper 對齊原 WAV 並依段落切頁，不呼叫文字模型；backend 依 runtime lock 以一次文字模型呼叫描述語意分鏡；再以 `/video`（`stage=render`）帶回分鏡驗證版面並渲染。每段講稿（beat）輸出 1～3 頁，各頁獨立選版型；全集上限 24 頁，每段上限為 min(3, 24 ÷ 段數)，由 schema 保證。講稿的每個主題都要有對應的頁或卡，同一段先後講兩個版型不同的主題時拆頁，不丟主題也不把性質塞成步驟。第 2 頁起以逐字取自本段講稿的頁 `anchor` 決定換頁位置，換成段內實測起點（cue 或字幕開頭），子頁可從某句字幕開始並與前一頁共用該 cue；頁 anchor 對不到、倒退、不在本段或擠掉後頁所需的起點時，改放在前後換頁點之間居中的實測起點；段內實測起點少於頁數時，放不下獨立起點的頁把節點併入前一頁（沿用前一頁標題；同為 concept 或 flow 時保留版型，否則改為 concept 聚焦卡，exchange 訊息寫成「傳送方 → 接收方」），不丟內容；併入後放不下才回報 `VIDEO_LAYOUT_INVALID`。exchange 至少兩則訊息，只有一則或還有條件要說明時改用 concept；同一組各只有一句的短項目合成一張卡。頁碼、章節列表、換頁 crossfade 都依實測頁起訖計算。版型：concept 主重點與支持說明、comparison 比較群組、flow 有來源的相鄰步驟、exchange 兩個參與者間的往返訊息；輸出短文字與節點／關係索引，每個節點（exchange 為每則訊息）另輸出 `anchor`（逐字取自本段講稿、落在該頁範圍內、標示開始講這個節點的片段）與 0～2 個 `key_terms`（逐字取自節點文字的重點詞，優先技術名稱），不輸出 x/y/w/h、秒數或索引。`backend/src/runtime/podcast/podcast_video_layout.py` 只採用逐字出現在本段講稿、且落在該頁範圍內的節點 anchor，換算成頁內實測起點（teaching cue 或其中字幕的開頭），不生成新秒數；對不到時不讓整份失敗：第一張卡固定從頁首開始，其後對不到或倒退的 anchor 改用前一張之後的下一個實測起點，comparison 退回頁首，exchange 與前一則訊息同時出現。頁內實測起點少於節點時（例如字幕只有段落粒度），相鄰節點依序共用一張卡。重點詞必須逐字出現在節點說明（說明裡找不到時才改找標籤的一部分），以中文字寬計不超過 16 字（英數字算半個）、不可等於整段文字，單一字母／符號與單獨數值（例如 `L`、`0.09`）不標，重疊或不符的詞直接丟掉，只標該詞第一次出現的位置；英數開頭或結尾的詞要有詞邊界，前後緊接英數字或 `-_.:/=` 時不算（例如不把 `CDN-Cache-Control` 開頭的 `CDN` 標出），改找下一個合格位置，都沒有就丟掉。中文詞不受此限。新工作以真實字型量測編譯成 `podcast-storyboard/v4`：concept／flow 為聚焦版面（左側章節列列出本頁所有節點並以待講／正在講／已講完三態顯示，flow 以連線表示步驟順序；右側同一區域依講述時間只顯示正在講的那張卡，句子完整保留）；comparison 維持並排，依各欄 anchor 點亮正在講的那欄；exchange 維持參與者與箭頭圖，訊息依 anchor 出現。所有 v4 內容停在 y=850 以上，不蓋到播放器底部字幕；放不下回報 `VIDEO_LAYOUT_INVALID`，不縮到不可讀或截字。拉丁縮寫與單位能放進一行時不在詞內斷行，重複量測使用有界快取。

分鏡只生成一次，不另做 AI 內容審查或自動重寫（見[測試文件](testing.md#podcast-現行驗證範圍)）。版型不當成新的知識依據。沒有模型幾何不代表任何內容皆可容納，過長文字或無效語意索引仍會拒絕。

`backend/src/runtime/podcast/podcast_video_render.py` 沿用有限圖形與 1920×1080／60fps MP4（CPU 繪圖，H.264 可選 CPU／NVENC 編碼），不執行模型程式碼。reveals 由語意目標的 cue 編譯、同 cue 合併，顯示後保留至頁尾；相關節點不晚於連線出現，單位與必要條件仍由內容審查核對。v4 聚焦頁的卡片在下一張開始時短暫交叉淡化，章節列同步改變狀態；重點詞以同字級、同斷行的卡片主色字加淡色底呈現，於所屬卡片被講到時淡入。文字行距為 1.5 倍字級。comparison／exchange 由 `backend/src/runtime/podcast/podcast_video_motion.py` 以 manifest、實測 timeline 與目前媒體秒數直接計算狀態：節點及文字淡入、線條／箭頭 draw-on、焦點明暗與淡底平滑轉移，已出現的次要內容仍保留。exchange 指示沿既有箭頭一次性推進並移交節點焦點；不循環、不表示實際封包速度。同一 anchor 的目標同時聚焦，不編造更細的先後。換頁後使用短 crossfade，舊頁以邊界前的確定畫格計算，底部提示與進度仍取目前時間。固定的視覺時長上限皆受實測窗口限制；seek／倍速沒有前一影格的殘留狀態。重點詞標記不設必填配額。

新影片的渲染結果依 `flat-report/v4` 與 `podcast-storyboard/v4` 驗證後才發布。讀取已完成的 MP4 與已保存的 manifest 時，會沿用既有成品。

新影片底部只放短焦點提示，完整字幕保留 WebVTT，由播放器設定中的字幕按鈕切換。播放器沿用瀏覽器 VTT cue 的實測時序，在可換行的字幕區呈現；字幕底緣依控制列高度與 viewport 調整，避免手機長字幕裁切或被播放控制遮住。既有 MP4 不會自動重製。發布時仍檢查來源、音訊、講稿雜湊、擁有者與工作狀態。

相同視覺狀態的頁面使用最多兩頁快取。Linux 影格 pipe 使用 1 MiB 緩衝。每集暫存檔在處理後清除。渲染使用 Noto Sans CJK 字型，不需另外下載影片生成模型。編碼器失敗直接回報，來源不足或驗證失敗維持失敗狀態。

## 匯出與問答定位

按集匯出由保存音訊（FLAC，舊集為 WAV）在記憶體轉出的 MP3、已完成影片的 MP4，以及具時間軸的逐字稿 Markdown。逐字稿保留保存的主持人名字、段落起訖時間與本集重點／來源。沒有影片或有效時間軸時不顯示相應格式，不臨時生成或推算時間。

小幫手 API 仍接受 Podcast 指涉片段。文字問答使用 `context`，錄音使用 `X-Studydy-Podcast-Context`，內容包含 Podcast ID、分集索引、講稿雜湊與文字範圍。後端核對擁有者、固定教材版本及引用位置；指涉片段用來理解問題，回答引用從該版本檢索到的教材原文。資料庫的 `voice_turns.context` 保存定位及來源引用。Podcast 刪除後，後端拒絕用該定位提出新問題，既有回答依小幫手的保存規則保留。

播放、seek、聽完及 Voice 問答皆不產生 mastery 作答事件。教材學習與建議順序見[學習與評量](learning.md#自選概念與建議順序)。
