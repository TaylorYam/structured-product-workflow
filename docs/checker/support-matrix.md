# 支援範圍與文件索引

核實日期：2026-12-14。依據：上手註冊表 `src/fcn_checker/issuers.py`、支援樣態設定 `config/issuer_prefixes.toml`，以及各上手 parser、規則與測試。下面「開放自動核對的商品種類」表由 `tests/checker/test_issuer_registry.py` 對照設定檔（設定檔再和註冊表雙向對照），對不上時測試失敗（workflow #716）；其他段落是人工維護的說明。

## 文件如何使用

- 支援範圍以本頁及設定為準；共用判定見[共用核對規則](rules/shared-check-rules.md)、[審查標準](rules/review-standard.md)及[投資人須知核對規則](rules/iis-check-rules.md)。
- 範本文件的樣本總表、探勘結果與日期決策是歷史證據，不等於目前全部交易都通過。現行資料契約見[資料契約](data-contract.md)，公司上線須另依[驗收流程](acceptance.md)。
- ADR 記錄當時的架構決策；已取代的 ADR、BARC 詢價表與舊版參考條件表只供回溯。現行核對只讀[共用參考條件表](order-formats/reference-sheet.md)。

## 已實作的上手

14 家均已登記說明書（TS）與投資人須知（IIS）範本；MS、UBS 只支援文件規格列出的新版。範本有實作不代表該上手所有樣態都已取得樣本或通過驗收。

| 上手 | 編號 | 說明書範本 | 投資人須知範本 | 參考條件表對照 | 專屬規則 |
|---|---|---|---|---|---|
| BARC | `029` | [barc-zh-pd](templates/barc-zh-product-description.md) | [barc-zh-iis](templates/barc-zh-iis.md) | [共用格式](order-formats/reference-sheet.md) | [核對規則](rules/barc-check-rules.md) |
| HSBC | `325` | [hsbc-zh-pd](templates/hsbc-zh-product-description.md) | [hsbc-zh-iis](templates/hsbc-zh-iis.md) | [欄位來源](order-formats/hsbc-fcn-reference.md) | [核對規則](rules/hsbc-check-rules.md) |
| MS | `147` | [ms-zh-pd](templates/ms-zh-product-description.md) | [ms-zh-iis](templates/ms-zh-iis.md) | [欄位來源](order-formats/ms-fcn-reference.md) | [核對規則](rules/ms-check-rules.md) |
| BNP | `082` | [bnp-zh-pd](templates/bnp-zh-product-description.md) | [bnp-zh-iis](templates/bnp-zh-iis.md) | [欄位來源](order-formats/bnp-fcn-reference.md) | [核對規則](rules/bnp-check-rules.md) |
| SG | `037` | [sg-zh-pd](templates/sg-zh-product-description.md) | [sg-zh-iis](templates/sg-zh-iis.md) | [欄位來源](order-formats/sg-fcn-reference.md) | [核對規則](rules/sg-check-rules.md) |
| CITI | `159` | [citi-zh-pd](templates/citi-zh-product-description.md) | [citi-zh-iis](templates/citi-zh-iis.md) | [欄位來源](order-formats/citi-fcn-reference.md) | [核對規則](rules/citi-check-rules.md) |
| JPM | `076` | [jpm-zh-pd](templates/jpm-zh-product-description.md) | [jpm-zh-iis](templates/jpm-zh-iis.md) | [欄位來源](order-formats/jpm-fcn-reference.md) | [核對規則](rules/jpm-check-rules.md) |
| NOMURA | `156` | [nomura-zh-pd](templates/nomura-zh-product-description.md) | [nomura-zh-iis](templates/nomura-zh-iis.md) | [欄位來源](order-formats/nomura-fcn-reference.md) | [核對規則](rules/nomura-check-rules.md) |
| GS | `148` | [gs-zh-pd](templates/gs-zh-product-description.md) | [gs-zh-iis](templates/gs-zh-iis.md) | [欄位來源](order-formats/gs-fcn-reference.md) | [核對規則](rules/gs-check-rules.md) |
| NATIXIS | `328` | [natixis-zh-pd](templates/natixis-zh-product-description.md) | [natixis-zh-iis](templates/natixis-zh-iis.md) | [欄位來源](order-formats/natixis-fcn-reference.md) | [核對規則](rules/natixis-check-rules.md) |
| CA | `086` | [ca-zh-pd](templates/ca-zh-product-description.md) | [ca-zh-iis](templates/ca-zh-iis.md) | [欄位來源](order-formats/ca-fcn-reference.md) | [核對規則](rules/ca-check-rules.md) |
| BBVA | `326` | [bbva-zh-pd](templates/bbva-zh-product-description.md) | [bbva-zh-iis](templates/bbva-zh-iis.md) | [欄位來源](order-formats/bbva-fcn-reference.md) | [核對規則](rules/bbva-check-rules.md) |
| DBS | `078` | [dbs-zh-pd](templates/dbs-zh-product-description.md) | [dbs-zh-iis](templates/dbs-zh-iis.md) | [欄位來源](order-formats/dbs-fcn-reference.md) | [核對規則](rules/dbs-check-rules.md) |
| UBS | `092` | [ubs-zh-pd](templates/ubs-zh-product-description.md) | [ubs-zh-iis](templates/ubs-zh-iis.md) | [欄位來源](order-formats/ubs-fcn-reference.md) | [核對規則](rules/ubs-check-rules.md) |

## 開放自動核對的商品種類

下表是 `config/issuer_prefixes.toml` 的 `[auto_check_products]`（白名單，#302、ADR 0027），一個商品種類一列；新增或開放一組只改該商品那一列（括號寫 Issue 編號，測試不看括號）。「上手 X 開放商品種類 Y」只在註冊表的範本（`Template.products`）與這個設定檔宣告，兩邊雙向對照；其他文件不再整份列出各商品開放給哪些上手，改指到這張表；ADR 與各組合規則文件開頭的開放順序是當時的決定，各組合的參考條件表對照只寫自己那一組。參考條件表 Product 欄（不分大小寫）沒列、或沒開放給該上手的商品，照不支援樣態處理：兩份都停止條件核對、不回填、不能人工放行，請人工核對；人工核對完在 workflow 的「7 人工維護」按「人工核對完成…」輸入 ISIN 與比價日、鎖住，才會比價（workflow #527）。Product 空白或表上沒有這欄時照 FCN。說明書或投資人須知辨識不到已支援的範本時，仍以檔名的商品代號查參考條件表：恰好一列、且 Product 沒開放給檔名上手編號對應的上手，同樣照不支援樣態處理，錯訊寫「還沒開放」而不是範本不符（workflow #426）。

| 商品種類 | 開放的上手 |
|---|---|
| FCN | 全部 |
| FCN_Express | BARC（#304）、CA（#305）、HSBC（#306） |
| Super Bull | BNP（#311）、CA（#312）、HSBC（#314） |
| BEN | CA（#377）、HSBC（#375）、MS（#376）、SG（workflow #637） |
| DACN | BARC（#547）、BNP（#548）、CA（#600）、DBS（#370）、GS（#601）、HSBC（#644）、JPM（#643）、MS（#550）、NATIXIS（#371）、NOMURA（#368）、SG（#369）、UBS（#549） |
| FCN_Stepdown | BARC（#544）、NATIXIS（#545）、CA（#546）、UBS（#641）、BNP（#642） |
| Snowball | CA（workflow #666）、SG（workflow #667） |
| Snowball_Stepdown | CA（workflow #666） |

Super Bull 只支援 KO 每期觀察＋非記憶式＋無 KI（`Period End`＋`NONE`），其他樣態照不支援樣態轉人工，所有上手共用。BNP Super Bull 的文件：[說明書範本](templates/bnp-zh-super-bull.md)、[投資人須知範本](templates/bnp-zh-super-bull-iis.md)、[參考條件表對照](order-formats/bnp-super-bull-reference.md)、[核對規則](rules/bnp-super-bull-check-rules.md)（只支援 2026-06 以後的範本版本）。CA Super Bull 的文件：[說明書範本](templates/ca-zh-super-bull.md)、[投資人須知範本](templates/ca-zh-super-bull-iis.md)、[參考條件表對照](order-formats/ca-super-bull-reference.md)、[核對規則](rules/ca-super-bull-check-rules.md)（只支援現行版範本；境外人民幣轉人工）。HSBC Super Bull 的文件：[說明書範本](templates/hsbc-zh-super-bull.md)、[投資人須知範本](templates/hsbc-zh-super-bull-iis.md)、[參考條件表對照](order-formats/hsbc-super-bull-reference.md)、[核對規則](rules/hsbc-super-bull-check-rules.md)（支援舊版（自動提前贖回）、新版（自動提前到期，workflow #606）與過渡版（名稱自動提前到期、條文結構同舊版，#640）範本；1～4 檔標的、期初定價開盤／收盤／VWAP 都有樣本；新版與過渡版的單一標的、非美元、KO% ≠ K%、多個決定日轉人工）。

BEN 沒有 KO、沒有定期配息、無 KI，只在到期判定（[ADR 0029](../adr/0029-ben.md)）；參考條件表的參與率(%) 只有 BEN 核對，沒有這欄或空白轉人工。HSBC BEN 的文件：[說明書範本](templates/hsbc-zh-ben.md)、[投資人須知範本](templates/hsbc-zh-ben-iis.md)、[參考條件表對照](order-formats/hsbc-ben-reference.md)、[核對規則](rules/hsbc-ben-check-rules.md)（只支援現行版範本的 Maxi 與 Digital；Maxi 1 檔或 4 檔以上標的、Digital 2 檔以上標的、非美元轉人工；參與率由到期公式推得：Maxi 100、Digital 0）。CA BEN 的文件：[說明書範本](templates/ca-zh-ben.md)、[投資人須知範本](templates/ca-zh-ben-iis.md)、[參考條件表對照](order-formats/ca-ben-reference.md)、[核對規則](rules/ca-ben-check-rules.md)（只支援現行版 Bonus 範本；KO 價欄版、早期版與 Digital 轉人工、不能人工放行；1 檔或 3 檔以上標的、非美元、境外人民幣、標的報價幣別和計價幣別不同轉人工；K% 不是 100 照規則核對（待樣本驗證）；參與率讀第 9 項）。MS BEN 的文件：[說明書範本](templates/ms-zh-ben.md)、[投資人須知範本](templates/ms-zh-ben-iis.md)、[參考條件表對照](order-formats/ms-ben-reference.md)、[核對規則](rules/ms-ben-check-rules.md)（只支援現行版範本的一般 BEN 與 Digital，各有 lookback；一般 BEN 1 檔或 4 檔以上標的、Digital 2 檔以上標的、非美元轉人工；參與率讀說明書 §15(3)；lookback 的回顧結束日核對並回填參考條件表「回顧結束日」）。SG BEN 的文件（workflow #637 已實作）：[說明書範本](templates/sg-zh-ben.md)、[投資人須知範本](templates/sg-zh-ben-iis.md)、[參考條件表對照](order-formats/sg-ben-reference.md)、[核對規則](rules/sg-ben-check-rules.md)（只支援現行版範本，樣本都是 Digital（參與率 0），寫法不同轉人工、不能人工放行；2 檔以上標的、美元與境外人民幣以外的計價、門檻價 % ≠ 執行價 % 轉人工；紅利門檻讀第 8 項門檻價 %；情境金額不驗算）。Barclays BEN（workflow #645）只做範本辨識、不在上表開放：[說明書範本](templates/barc-zh-ben.md)、[投資人須知範本](templates/barc-zh-ben-iis.md)、[核對規則](rules/barc-ben-check-rules.md)（樣本只有 1 份 Digital；認得出是 Barclays BEN 時說明書與投資人須知都交「不支援的範本版本」轉人工、不能人工放行，不退回 BARC FCN／DACN／Stepdown 範本；參考條件表寫 BEN 時照「還沒開放」轉人工）。

Snowball 沒有固定配息：自動提前出場時領面額 ×(100% + 累積到出場那期的紅利)，不曾出場時到期依下限價判定（[ADR 0033](../adr/0033-stepdown-snowball.md)）；參考條件表 `Coupon p.a. (%)` 存紅利，`KO降幅(%)` 空白、`-` 或 0 視為不降。`Snowball_Stepdown` 只開放 CA；核對不分 Snowball 與 Snowball_Stepdown（Snowball 就是降幅 0 的 Snowball_Stepdown，Yam 2026-12-03 決定，workflow #670）。SG Snowball 的文件（workflow #667 已實作）：[說明書範本](templates/sg-zh-snowball.md)、[投資人須知範本](templates/sg-zh-snowball-iis.md)、[參考條件表對照](order-formats/sg-snowball-reference.md)、[核對規則](rules/sg-snowball-check-rules.md)（只支援 KO% 每期固定往下降的現行版範本，KO% 每期相同或寫法不同轉人工、不能人工放行；美元以外、12 個月以外、3 檔以外、Non-Call ≠ 1、第 1 期 KO% ≠ 100% 轉人工；紅利只比文字、不算每期累積紅利；情境依文件自己的公式驗算，剩餘金額照第 8 項無條件進入至 2 位或照實際乘積位數寫都通過（Yam 2026-12-03 決定，核對規則 §9 SNOW-667-05）；投資人須知寫 `美金` 是美元的別名（SNOW-667-09））。

KI 每期觀察（MKI）的 DACN 在流程各階段都不支援、全程人工建檔與追蹤（2026-11-02 使用者決定，workflow #386；等量變多再另開 Issue 支援）：各上手 DACN 核對都不會自動通過（Nomura、SG、Natixis、Barclays 照沒有樣本的型態轉人工覆核；BNP、UBS、JPM 錯訊寫「每期觀察 KI 維持人工處理（#386）」；MS、JPM、HSBC 的 KI 每期觀察在不支援樣態清單（下表），整批停止條件核對；DBS 讀不到每期觀察的下限觸發事件而轉人工覆核，參考條件表寫 `P` 是 DBS 的不支援樣態；還沒開放的上手照未開放商品轉人工核對）。各家 DACN 的範本版本只看寫法、不看交易日（2026-11-02 使用者決定，workflow #409；Barclays #547、BNP #548、UBS #549、MS #550、CA #600、JPM #643、HSBC #644 照同一原則）。

Nomura DACN 的文件（workflow #368 已實作）：[說明書範本](templates/nomura-zh-dacn.md)、[投資人須知範本](templates/nomura-zh-dacn-iis.md)、[參考條件表對照](order-formats/nomura-dacn-reference.md)、[核對規則](rules/nomura-dacn-check-rules.md)（只支援現行版範本；沒有樣本的型態轉人工）。

SG DACN 的文件（workflow #369 已實作）：[說明書範本](templates/sg-zh-dacn.md)、[投資人須知範本](templates/sg-zh-dacn-iis.md)、[參考條件表對照](order-formats/sg-dacn-reference.md)、[核對規則](rules/sg-dacn-check-rules.md)（只支援現行版範本；沒有樣本的型態轉人工；美元與日圓計價、保證 1 期、2 期都支援）。

DBS DACN 的文件（workflow #370 已實作）：[說明書範本](templates/dbs-zh-dacn.md)、[投資人須知範本](templates/dbs-zh-dacn-iis.md)、[參考條件表對照](order-formats/dbs-dacn-reference.md)、[核對規則](rules/dbs-dacn-check-rules.md)（只支援現行版範本；沒有樣本的型態轉人工；DBS 不支援樣態照舊）。

Natixis DACN 的文件（workflow #371 已實作）：[說明書範本](templates/natixis-zh-dacn.md)、[投資人須知範本](templates/natixis-zh-dacn-iis.md)、[參考條件表對照](order-formats/natixis-dacn-reference.md)、[核對規則](rules/natixis-dacn-check-rules.md)（只支援現行版範本；KO 每日＋記憶式、多標的、KI 無／到期／每日、美元與日圓、保證 1 期；其他沒有樣本的型態轉人工）。

BARC FCN_Stepdown 的文件（workflow #544 已實作；其他上手的 Stepdown 開放前照未開放商品轉人工核對）：[說明書範本](templates/barc-zh-stepdown.md)、[投資人須知範本](templates/barc-zh-stepdown-iis.md)、[參考條件表對照](order-formats/barc-stepdown-reference.md)、[核對規則](rules/barc-stepdown-check-rules.md)（KO% 每期固定往下降、記憶式、KO 每日或每期觀察；非記憶式與不等距轉人工；D 型比價日每一期都填，ADR 0033）。

Natixis FCN_Stepdown 的文件（workflow #545 已實作）：[說明書範本](templates/natixis-zh-stepdown.md)、[投資人須知範本](templates/natixis-zh-stepdown-iis.md)、[參考條件表對照](order-formats/natixis-stepdown-reference.md)、[核對規則](rules/natixis-stepdown-check-rules.md)（KO% 每期固定往下降、記憶式、KO 每日或每期觀察；第 14 項每期 KO 表用 `t` 對齊第 12 項；說明書的 CJK 相容字先轉換；早期版面投資人須知轉人工；D 型比價日每一期都填，ADR 0033）。

CA FCN_Stepdown 的文件（workflow #546 已實作）：[說明書範本](templates/ca-zh-stepdown.md)、[參考條件表對照](order-formats/ca-stepdown-reference.md)、[核對規則](rules/ca-stepdown-check-rules.md)；投資人須知用 CA FCN 的 [`ca-zh-iis`](templates/ca-zh-iis.md)（KO% 每期固定往下降、記憶式、KO 每日、Non-Call 1；第 9 項 (1)(b) 每期 KO 表用 `i` 對齊配息表；2026-06 以前的舊範本與沒有樣本的型態轉人工；D 型比價日每一期都填，ADR 0033）。

UBS FCN_Stepdown 的文件（workflow #641 已實作）：[說明書範本](templates/ubs-zh-stepdown.md)、[參考條件表對照](order-formats/ubs-stepdown-reference.md)、[核對規則](rules/ubs-stepdown-check-rules.md)；投資人須知用 UBS FCN 的 [`ubs-zh-iis`](templates/ubs-zh-iis.md)（KO% 每期固定往下降、記憶式、KO 每日、Non-Call 1、KI 到期觀察、多標的、美元；商品基本資料八每期 KO 表用期別對齊配息表；每期 KO 格寫「目標價格之N%」與沒有樣本的型態轉人工；D 型比價日每一期都填，ADR 0033）。

BNP FCN_Stepdown 的文件（workflow #642 已實作）：[說明書範本](templates/bnp-zh-stepdown.md)、[投資人須知範本](templates/bnp-zh-stepdown-iis.md)、[參考條件表對照](order-formats/bnp-stepdown-reference.md)、[核對規則](rules/bnp-stepdown-check-rules.md)（KO% 每期固定往下降、記憶式、KO 每期觀察、Non-Call 1、KI 到期觀察、多標的，幣別照 BNP FCN（workflow #659）；第一章第 14 項日期表多一欄每期 KO%，名稱和 BNP FCN 相同；沒有樣本的型態轉人工）。

Barclays DACN 的文件（workflow #547 已實作）：[說明書範本](templates/barc-zh-dacn.md)、[投資人須知範本](templates/barc-zh-dacn-iis.md)、[參考條件表對照](order-formats/barc-dacn-reference.md)、[核對規則](rules/barc-dacn-check-rules.md)（只支援現行版範本；名稱和 FCN 相同，靠 §14 配息公式辨識；KO 每日＋記憶式、多標的、KI 無／到期、美元、保證 1 期；其他沒有樣本的型態轉人工；§16 一般、最差情況用文件寫的 n/N 驗算每期配息、累積、最終現金交割金額與總報酬率（workflow #577；n/N 本身不核，N 是 0、算式重複或金額不是 0 卻沒寫期數轉人工）；依假設算出的年化報酬率不核）。

BNP DACN 的文件（workflow #548 已實作）：[說明書範本](templates/bnp-zh-dacn.md)、[投資人須知範本](templates/bnp-zh-dacn-iis.md)、[參考條件表對照](order-formats/bnp-dacn-reference.md)、[核對規則](rules/bnp-dacn-check-rules.md)（只支援現行版範本；靠 §15 配息公式與「定界價格」辨識，名稱另當條件；KO 每日＋記憶式、多標的、KI 每日／到期、美元、保證 1 期；KI 每期觀察（MKI）照 #386 轉人工；其他沒有樣本的型態轉人工；§18 自動提前贖回以外的情境用文件寫的 n/M 驗算第 2 期起配息、累積與總報酬率（workflow #576；n/M 本身不核，M 是 0 或算式重複轉人工）；依假設算出的年化報酬率不核（最佳情況寫的 n ≠ M 時也不核））。

UBS DACN 的文件（workflow #549 已實作）：[說明書範本](templates/ubs-zh-dacn.md)、[投資人須知範本](templates/ubs-zh-dacn-iis.md)、[參考條件表對照](order-formats/ubs-dacn-reference.md)、[核對規則](rules/ubs-dacn-check-rules.md)（只支援現行版範本；名稱 `區間累計配息`／`Range Accrual`，靠八的變動配息率與「區間下限價」辨識；KO 每日（記憶式、非記憶式都有樣本）、多標的、無 KI、美元、保證 1 期；其他沒有樣本的型態轉人工；名稱觀察方式字樣、`一籃子`、nt 單一標的寫法、情境年化報酬率暫定做法待使用者決定）。

MS DACN 的文件（workflow #550 已實作）：[說明書範本](templates/ms-zh-dacn.md)、[投資人須知範本](templates/ms-zh-dacn-iis.md)、[參考條件表對照](order-formats/ms-dacn-reference.md)、[核對規則](rules/ms-dacn-check-rules.md)（只支援現行版範本；名稱 `區間累積配息`／`Range Accrual`，靠第 15 項 n(j) 比執行價辨識，配息門檻 = 執行價；KO 每日＋記憶式、2～4 檔標的、KI 到期、美元、保證 1 期；KI 每期觀察（MKI）在 MS 的不支援樣態清單，停止條件核對、不能人工放行；其他沒有樣本的型態轉人工；情境二～四用文件寫的 n/M 驗算區間計息每期配息與損益加總（workflow #578；n/M 本身不核，最後一步讀不出、M 是 0 或損益裡的區間計息項對不上轉人工）；依假設算出的年化報酬率不核）。

CA DACN 的文件（workflow #600 已實作）：[說明書範本](templates/ca-zh-dacn.md)、[投資人須知範本](templates/ca-zh-dacn-iis.md)、[參考條件表對照](order-formats/ca-dacn-reference.md)、[核對規則](rules/ca-dacn-check-rules.md)（只支援現行版範本；名稱 `區間計息`／`Range Accrual Autocall Note`，靠第 9 項 (a) 區間累積配息公式與 n 比「配息觸發價」辨識，配息門檻 = 執行價；說明書沒有年利率，月配息率與情境一年化報酬率比參考條件表；KO 每日＋記憶式、多標的、KI 無／到期、美元、保證 1 期；KI 每期觀察（MKI）在 CA 的不支援樣態清單；其他沒有樣本的型態轉人工；情境二、三用文件寫的 n/M 驗算固定配息、區間累積配息與累積配息；依假設算出的年化報酬率不核）。

CA Snowball／Snowball_Stepdown 的文件（workflow #666 已實作）：[說明書範本](templates/ca-zh-snowball.md)、[投資人須知範本](templates/ca-zh-snowball-iis.md)、[參考條件表對照](order-formats/ca-snowball-reference.md)、[核對規則](rules/ca-snowball-check-rules.md)（兩種商品同一組範本、核對不分：KO 降幅不看 Product，表上空白、`-` 或 0 是不降，只比數字（workflow #670）；只支援現行版、記憶式、KI 期末觀察、KO% 每期固定往下降；年化紅利和 `Coupon p.a. (%)` 比；3 檔以外、非美元、12 個月以外、Non-Call ≠ 1 轉人工，待樣本驗證；KO 月份與比價日從 Non-Call 那個月到天期前一個月 = KO 表觀察日；情境一的紅利和 KO 表第 k 列比，對不上轉人工）。

GS DACN 的文件（workflow #601，已實作、已開放自動核對）：[說明書範本](templates/gs-zh-dacn.md)、[投資人須知範本](templates/gs-zh-dacn-iis.md)、[參考條件表對照](order-formats/gs-dacn-reference.md)、[核對規則](rules/gs-dacn-check-rules.md)（只支援現行版範本；名稱 `區間累計配息`／`Range Accrual`，靠第 14 項 n 比「應計執行價格」辨識，配息門檻 = 應計執行價格 %；KO 每日＋記憶式、多標的、KI 無／到期、美元；保證期數 = Non-Call（樣本 1、2 期）；KI 每期觀察（MKI）在 GS 的不支援樣態清單；其他沒有樣本的型態轉人工；情境配息表用文件寫的 n/N 驗算固定列、區間累計列與配息總額；情境 3 的平均年化報酬率不核）。

JPM DACN 的文件（workflow #643，已實作、已開放自動核對）：[說明書範本](templates/jpm-zh-dacn.md)、[投資人須知範本](templates/jpm-zh-dacn-iis.md)、[參考條件表對照](order-formats/jpm-dacn-reference.md)、[核對規則](rules/jpm-dacn-check-rules.md)（只支援現行版範本；名稱 `連結股權區間配息`／`Callable Range Accrual Coupon Note`，靠第 8 項 N1 比「執行價」與 `x N1/N2` 辨識，配息門檻 = 執行價 %；美元、日圓計價（標的報價幣別同計價幣別）、KO 每日觀察、多標的記憶式或單一標的、1～4 檔、KI 無／到期、保證期數 = Non-Call = 1、日期表 D-4 排法；KI 每期觀察（MKI）在 JPM 的不支援樣態清單；其他沒有樣本的型態轉人工；情境配息算式用文件寫的 n/N 驗算，平均年化報酬率不核；JPM 連結利率的 Range Accrual 不是 ELN，名稱沒有 `Link to Equity Securities`，不會辨識成本範本）。

HSBC DACN 的文件（workflow #644，已實作、已開放自動核對）：[說明書範本](templates/hsbc-zh-dacn.md)、[投資人須知範本](templates/hsbc-zh-dacn-iis.md)、[參考條件表對照](order-formats/hsbc-dacn-reference.md)、[核對規則](rules/hsbc-dacn-check-rules.md)（只支援現行版範本；名稱 `自動提前到期區間累計配息股權連結`／`Autocallable Floored Accrual Notes`，靠第 11 條(1) nt 比「區間下限價」辨識，配息門檻 = 第 12 條(1) 區間下限價欄頭 %；美元計價、KO 每日觀察（記憶式與非記憶式）、4 檔、無 KI、保證期數 = Non-Call = 1；KI 每期觀察（MKI）在 HSBC 的不支援樣態清單；其他沒有樣本的型態轉人工；情境配息算式用文件寫的 n/Nt 驗算，平均年化報酬率不核；2 份樣本的投資人須知都是 5 頁，照共用規則（剛好 4 頁）判 `iis.pages`、`iis.page_totals` 不一致，所以 HSBC DACN 投資人須知目前不會自動通過、要人工核對；是否改審查標準或加上手例外待 Yam 決定，追蹤在 workflow #663）。

## 目前設定明確不支援的樣態

下表是 `config/issuer_prefixes.toml` 的 `[unsupported_variants]`，不是 parser 能力或樣本涵蓋率的完整清單。參考條件表、說明書或同商品投資人須知任一邊明確是黑名單樣態，兩份都停止條件核對、不回填、不能人工放行。未列入黑名單的組合仍須通過範本、必要欄位與規則檢查。

| 上手 | 不支援樣態 |
|---|---|
| BARC | KI 每期觀察 |
| HSBC | KI 每期觀察 |
| MS | KI 每期觀察 |
| BNP | 無設定黑名單（仍受範本與規則限制） |
| SG | 無設定黑名單（仍受範本與規則限制） |
| CITI | 無設定黑名單（仍受範本與規則限制） |
| JPM | KI 每期觀察 |
| NOMURA | 無設定黑名單（仍受範本與規則限制） |
| GS | KO 每期觀察＋記憶式、KO 每期觀察＋非記憶式、KI 每期觀察、Non-Call = 天期 |
| NATIXIS | 無設定黑名單（仍受範本與規則限制） |
| CA | KI 每期觀察 |
| BBVA | KO 每期觀察＋非記憶式、KI 每日觀察、KI 每期觀察、Non-Call = 天期 |
| DBS | 期初定價 VWAP、KO 每日觀察＋非記憶式、KO 每期觀察＋記憶式、KO 每期觀察＋非記憶式、KI 每日觀察、KI 每期觀察、Non-Call = 天期 |
| UBS | Non-Call = 天期（期初定價 VWAP 2026-11-06 開放，workflow #475） |

## 共用限制與維護

- 只處理可讀文字層 PDF，使用 PyMuPDF；沒有 OCR 或 LLM fallback。掃描、未知範本或讀不出的必核欄位不自動通過；混合型文件的圖像內容不會被 OCR 補讀。
- 標的中文名稱與外部價格正確性、各上手部分情境重算未涵蓋；逐項範圍見各上手規則的「不核對項目」及程式 `not_covered`，核對紀錄會列出（PANEL 不另列，structured-product-workflow #559）。
- 「受託投資」禁用語的共用交易日特例截止日為 **2026-10-30（含）**，10/31 起依原規則；詳見[審查標準 §2.12](rules/review-standard.md#212-禁用語特例改版前的舊範本2026-10-15-確認issue-247)。
- 日期表與情境參數由上手讀出標準資料，統一交給 `rules/schedule.py`、`rules/scenario.py` 核對；仍有上手專屬規則。共用規則不等於核對整份文件所有條款。
- 新增上手或改版依[上手導入流程](issuer-onboarding.md)；待辦與人工確認見[TODO](TODO.md)。
