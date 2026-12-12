# 0032: 人工核對完成：跳過自動核對、鎖住／Manual Check: Skipping the Automatic Check and Locking

- 狀態／Status: Accepted
- 日期／Date: 2026-11-09
- 追蹤／Tracking: #527、#648、#650、#660
- 補充／Completes: [ADR 0013](0013-check-from-database.md)（核對寫回後鎖住）、[ADR 0017](0017-manual-maintenance-tab.md)（人工維護）／ADR 0013 (locking after the check write-back) and ADR 0017 (manual maintenance)

## 繁體中文

### 背景

比價只看核對條件是「完成」、而且有比價日（`workflow.autocall_date`）；比價日、ISIN、發行日與 VWAP 的價格平常由「4 核對」讀說明書後寫回資料庫，寫回的同時鎖住。系統不支援的上手或商品種類（例如 DACN 還沒開放自動核對的上手）在核對是「未支援上手／不支援樣態」，不能人工放行，所以永遠沒有比價日，比價一直是「待確認：沒有比價日」，也不會鎖住。

### 決策

2026-11-09 使用者決定：

- 作業人員自己核對完說明書後，在「7 人工維護」直接輸入核對要回填的值，不另外匯入 Excel。
- 任何還沒鎖住的商品都可以用，不限系統不支援的上手。

做法（`sp_workflow.manual_check`）：

- 人工維護打開還沒鎖住的商品時有「人工核對完成…」：輸入 ISIN、比價日（一行一期、照期別：第 n 行是比價日_n，沒有比價日的期別寫「-」佔住，#648）；期初定價是 VWAP 時另外輸入各標的的進場價。原因沿用頁面上的原因欄。畫面有還沒存檔的修改時要先存檔。
- 寫入前的檢查全部列出，任一項不過就什麼都不寫：還沒鎖住；核對條件是完成；已有 Issue date（鎖住後不能改）；ISIN 是 2 碼英文＋9 碼英數＋1 碼數字；比價日 1～12 期、由小到大不重複、最後一個等於 Final valuation date（同比價前的檢查）；每日觀察＋KO 每期往下降（ADR 0033）時從第一個可提前出場期起每一期的結束日都要填（中間不能寫「-」）、最後一個在天期那一期（比價日_天期），否則擋下並說明（#648）；VWAP 每個標的都有大於 0 的進場價。
- 通過後在一個 transaction 裡照核對寫回的方式寫入（`product_terms.backfill`）：ISIN、比價日 1～12（照輸入的期別放，「-」與沒用到的期別寫空白）、VWAP 的四個價格（執行價、KI、KO 由進場價乘比例，比例空白時空白，同更正 VWAP 的算法）。值有改變時 `workflow.backfill_log` 留原值，結果檔欄寫「人工核對（人工維護）」；另記一筆項目「人工核對」、新值是原因（沒寫時「跳過自動核對」）的紀錄，然後鎖住。接著比價全部（同其他寫入後的比價），畫面重新打開這檔，換成更正的規則。
- 不寫核對結果（`workflow.check_result`）：沒有讀說明書，沒有核對結果可存。進度頁把回填紀錄裡那一筆「人工核對」當成一份核對結果（「人工核對：跳過自動核對」，核對日期是寫入時間），所以沒跑過核對的商品鎖住後照常是待寄信；進度的判斷順序不變。
- 打開之後資料庫的條件被改過（例如重新匯入起單資料）時不寫，請重新載入（同人工維護存檔）。輸入的進場價同核對條件取到小數第 4 位。
- 是不是 lookback 看說明書，系統判斷不了：BEN 的輸入視窗提醒先在編輯區填 Lookback end date 存檔。

2026-12-02 補充（#648，使用者決定 A＋C）：原本比價日「一行一個、依序」寫進比價日_1、2…，每日觀察只輸入第一個可提前出場日與最終比價日時落在第 1、2 格，和說明書核對回填的放法（最終比價日在天期那一期）不同：之後用資料庫來源核對判成比價日不一致，每日觀察＋KO 降幅的商品比價也把期數算少、後面各期用錯 KO%。改成：

- 照期別輸入，「-」佔住沒有比價日的期別，程式不猜期別（不依商品條件自動擺）。放法同說明書核對回填：每期觀察從第一個可提前出場期起每期都填；每日觀察填第一個可提前出場期與最後一期（天期那一期），中間寫「-」；每日觀察＋KO 每期往下降從第一個可提前出場期起填每一期的結束日（Non-Call 期間的期別寫「-」）：第一個有填的格子算 KO 第 1 期，Non-Call 期間的也填進去時 KO 會提早開始比、各期 KO% 錯位。輸入視窗寫出這個放法，確認時列出每個比價日放在哪一格；打開時已有的比價日照格子帶出（空白的期別帶「-」）。
- 每日觀察＋KO 降幅輸入不完整（中間有「-」，或最後一個不在天期那一期）時擋下並說明。
- 比價端保險：每日觀察＋KO 降幅、最後一個比價日的格子小於天期時比價待確認（「最後一個比價日在比價日_n，天期 m 個月，應在比價日_m」），不照錯的期數算。
- 已經用舊放法寫進去的商品這次不改正：鎖住後比價日不在更正範圍（ADR 0014），程式目前沒有改正的入口，怎麼改正另案決定（入口見下方 2026-12-02 再補充，#650）。每日觀察＋KO 降幅的會由上面的保險轉待確認；沒有降幅的比價不受影響（每日觀察只用第一個比價日與最終比價日），只有重新核對時判比價日不一致。

2026-12-02 再補充（#650，使用者決定另開 Issue 做改正入口、不直接改資料庫）：已鎖住商品的比價日可以在「7 人工維護」更正（`sp_workflow.manual_check.correct_autocall`）：

- 入口：打開已鎖住的商品時有「更正比價日…」，輸入視窗同人工核對完成的比價日欄（照期別、「-」佔住），帶出資料庫目前的比價日。原因沿用頁面上的原因欄；有還沒存檔的修改要先存檔。不限人工核對完成的商品（同 ADR 0014 的更正不限來源）。
- 檢查同人工核對完成：1～12 期、由小到大不重複、最後一個等於 Final valuation date、每日觀察＋KO 降幅從第一個可提前出場期起每一期都填且最後一個在天期那一期；不過時寫出原因、什麼都不寫。確認視窗列出改了哪幾格（更正前 → 更正後）。
- 寫入（一個 transaction）：只寫改了的格子，照核對寫回的方式（`product_terms.backfill`），`workflow.backfill_log` 留原值，結果檔欄寫「更正比價日（人工維護）」；另在 `workflow.term_correction` 留一筆已鎖住的更正（`locked` 是 true，`changes` 是「比價日_n」的更正前後，`previous` 是更正前的商品欄位，Windows 使用者名稱、時間、原因），和 ADR 0014 的更正查同一張表。沒有改任何格子時不寫入。接著比價全部，完成訊息寫這檔比價後的狀態，畫面重新打開這檔。
- 商品維持鎖住、核對結果不動、不寫「人工核對」那一筆（進度不變）。打開之後資料庫的條件或比價日被改過、或這檔已經不是鎖住的，不寫，請重新打開。
- 已出場的商品照樣可以更正。2026-12-11 改採（#660，使用者選 B）：事件全部來自比價的已出場商品，更正後放進比價的 `revisit`（拆股登記用的同一套，ADR 0024、#509）忽略原本的事件重新比；結果和原本不同時經 `replace_auto_events` 取代並留紀錄（不再出場或停在待確認、等股價就清掉事件），完成訊息寫出事件怎麼變（清掉、出場事件由什麼改為什麼，或結果相同沒有變）；清掉時重比結果是在庫才寫變回在庫，待確認或等股價寫出實際狀態與原因、請作業人員確認（#696）。理由：#648 以前用舊放法鎖住的每日觀察＋KO 降幅商品，比價可能照錯的期數算出 KO、寫了出場事件；只提醒的話錯的事件會留著，要作業人員一檔一檔到「8 進度」提出異議。比價事件本來就是比價算的，比價日改了重新算才一致。例外：有顧客贖回、舊清單等非比價來源事件的商品不重比、事件不動，完成訊息照舊提醒存續事件不會跟著改、結果和上手通知不同時到「8 進度」提出異議（同 #169）。沒有改任何格子時不寫入、也不比價。
- ISIN 仍不在更正範圍。

### 考慮過的替代方案

- **填參考條件表 Excel 後匯入**：可以一次很多檔、和回補 FCN 以外商品同一種格式，但要另外開檔案、對欄位；使用者選在人工維護直接輸入。
- **只限核對結果是未支援上手／不支援樣態的商品**：比較不會被誤用，但要先跑過一次核對才能用；使用者選不限。
- **依商品條件自動擺比價日（#648 的 B）**：每日觀察時最後一個放天期那一期、第一個放 Non-Call 那一期；作業人員不用知道慣例，但要假設每期一個月，不是月配的商品要另外處理；使用者選照期別輸入、程式不猜。
- **寫一筆核對結果、類別記「人工核對」**：進度頁的核對欄會有字，但 `check_result` 的類別、說明書檔名等欄是給核對結果用的，要改資料表；先用回填紀錄留痕，需要時再開 Issue。

### 後果

- 系統不支援的上手也能鎖住、比價；人工核對的商品之後照已鎖住的規則更正。
- 是否真的核對過由作業人員負責：寫入前再問一次，回填紀錄留下誰、何時、原因。
- 不需要新的資料表版本。

## English

### Context

Observation needs check terms that are 完成 (done) and observation dates (`workflow.autocall_date`). The observation dates, ISIN, issue date, and VWAP prices are normally written back by "4 核對" after reading the term sheet, and the write-back locks the product. Issuers or product types the system does not support (for example DACN from issuers not yet opened for automatic checking) come out of the check as 未支援上手／不支援樣態 (unsupported issuer or variant) and cannot be released by hand, so they never get observation dates, stay 待確認: 沒有比價日 (to confirm: no observation dates) in observation, and are never locked.

### Decision

The user decided on 2026-11-09:

- After checking the term sheet themselves, operators type the values the check would write back directly on "7 人工維護" (manual maintenance), rather than importing an Excel file.
- Any unlocked product may use it, not only unsupported issuers.

Implementation (`sp_workflow.manual_check`):

- When an unlocked product is open on manual maintenance, "人工核對完成…" (manual check done) asks for the ISIN and the observation dates (one line per period: line n is 比價日_n, with `-` holding a period that has no date, #648); when the initial pricing is VWAP it also asks for each underlying's initial price. The reason comes from the page's reason field. Unsaved edits must be saved first.
- All checks are listed before writing, and nothing is written if any fails: the product is unlocked; its check terms are 完成; it has an Issue date (which cannot change after locking); the ISIN is 2 letters, 9 letters or digits, and 1 digit; there are 1 to 12 observation dates, strictly increasing, the last equal to the Final valuation date (the same check observation makes); for daily KO with a KO step-down (ADR 0033) every period's end date from the first callable period is filled (no `-` in between) and the last is in the tenor's period (比價日_tenor), or the entry is rejected with the reason (#648); every VWAP underlying has an initial price above 0.
- When they pass, one transaction writes the values the way the check write-back does (`product_terms.backfill`): the ISIN, observation dates 1 to 12 (in the periods entered; `-` and unused slots blank), and the four VWAP prices (strike, KI, and KO derived from the initial price times the percentage, blank when the percentage is blank, as in VWAP corrections). Changed values keep their old value in `workflow.backfill_log` with 人工核對（人工維護） as the result file; one more row with item 人工核對 records the reason as its new value (跳過自動核對 when blank); then the product is locked. Observation then runs for all products (as after other writes), and the page reopens the product under the correction rules.
- No check result (`workflow.check_result`) is written: no term sheet was read, so there is no result to store. The progress page treats the backfill log's 人工核對 row as one check result ("人工核對: 跳過自動核對", dated when it was written), so a product never run through the check is 待寄信 once locked; the order of the progress rules is unchanged.
- Nothing is written when the database terms changed after opening (for example an order-sheet re-import); reload first, as with a manual-maintenance save. The entered initial prices are rounded to 4 decimals like calculated ones.
- Whether a product has a lookback comes from the term sheet and cannot be detected: for BEN the window reminds the operator to fill Lookback end date in the editor and save first.

Amended 2026-12-02 (#648, the user chose A+C): the dates used to go "one per line, in order" into 比價日_1, 2, and so on, so a daily-observed product entered with only the first callable date and the final valuation date landed in slots 1 and 2, unlike the term-sheet check write-back (the final valuation date in the tenor's period): a later check from the database reported the observation dates as different, and observation of daily KO with a step-down counted too few periods and used the wrong KO% for the later ones. Now:

- Dates are entered by period, with `-` holding a period that has no date; the program does not guess periods (no placement from the product terms). The layout matches the term-sheet check write-back: period-end observation fills every period from the first callable one; daily observation fills the first callable period and the last (the tenor's period), with `-` in between; daily observation with a KO step-down fills every period's end date from the first callable period (`-` for the Non-Call periods): the first filled slot counts as KO period 1, so filling Non-Call periods too would start KO observation early and shift each period's KO%. The window states this layout, the confirmation lists which slot each date goes to, and dates already stored are shown by slot (`-` for blank periods).
- An incomplete entry for daily KO with a step-down (a `-` in between, or the last date not in the tenor's period) is rejected with the reason.
- Observation safeguard: for daily KO with a step-down whose last observation date is in a slot below the tenor, observation is 待確認 ("最後一個比價日在比價日_n，天期 m 個月，應在比價日_m") instead of counting the wrong periods.
- Products already written with the old layout are not fixed here: observation dates of a locked product are outside the correction scope (ADR 0014) and the program has no way to fix them yet; how to fix them is decided separately (the entry is in the 2026-12-02 amendment below, #650). Daily KO with a step-down goes to 待確認 through the safeguard above; observation without a step-down is unaffected (daily observation uses only the first observation date and the final valuation date), and only a re-check reports the observation dates as different.

Amended again 2026-12-02 (#650; the user chose a new Issue for a correction entry over editing the database directly): observation dates of a locked product can be corrected on "7 人工維護" (`sp_workflow.manual_check.correct_autocall`):

- Entry: a locked product open on manual maintenance has "更正比價日…" (correct observation dates); the window has the manual check's observation-date box (by period, `-` holding a period) filled with the dates currently in the database. The reason comes from the page's reason field; unsaved edits must be saved first. It is not limited to manually checked products (ADR 0014 corrections are not limited by source either).
- Checks match the manual check: 1 to 12 strictly increasing dates, the last equal to the Final valuation date, and for daily KO with a step-down every period from the first callable one filled with the last in the tenor's period; on failure the reasons are shown and nothing is written. The confirmation lists the changed slots (before → after).
- Writing (one transaction): only changed slots are written, the way the check write-back does (`product_terms.backfill`); `workflow.backfill_log` keeps the old values with 更正比價日（人工維護） as the result file, and `workflow.term_correction` gets one locked correction row (`locked` true, `changes` holding 比價日_n before and after, `previous` the product columns before, plus the Windows user name, time, and reason), the same table as ADR 0014 corrections. Nothing is written when no slot changed. Observation then runs for all products, the completion message gives this product's pricing status, and the page reopens the product.
- The product stays locked, check results are untouched, and no 人工核對 row is written (progress is unchanged). Nothing is written when the terms or observation dates changed in the database after opening, or the product is no longer locked; reopen first.
- Exited products can still be corrected. Changed 2026-12-11 (#660, the user chose B): after the correction, an exited product whose events all come from observation is put in observation's `revisit` (the same mechanism as stock split entries, ADR 0024, #509) and observed again ignoring its old events; when the result differs, `replace_auto_events` replaces the events with a change record (cleared when the exit no longer happens or observation stops at 待確認 or 等股價), and the completion message states how the events changed (cleared, the exit changed from one event to another, or unchanged); when cleared, it says the product is back on book only if the new result is 在庫, and for 待確認 or 等股價 it gives the actual status and reason and asks the operator to check (#696). Reason: daily KO products with a step-down locked with the old layout before #648 may have had a KO calculated with the wrong periods and an exit event written; a reminder alone would leave the wrong event for operators to object to product by product on "8 進度". Observation events come from observation, so recalculating them after the dates change keeps them consistent. Exception: products with an event from another source, such as a recorded 顧客贖回 or a 舊清單 event, are not observed again and their events stay; the completion message still notes that lifecycle events do not change and to raise an objection on "8 進度" when the result differs from the issuer's notice (as in #169). Nothing is written or observed when no slot changed.
- The ISIN remains outside the correction scope.

### Alternatives considered

- **Filling in the reference workbook and importing it**: handles many products at once in the same format as the non-FCN product backfill, but needs a separate file and column matching; the user chose typing on manual maintenance.
- **Limiting it to products whose check result is unsupported issuer or variant**: harder to misuse, but needs a check run first; the user chose no limit.
- **Placing the dates from the product terms (option B of #648)**: for daily observation, the last date in the tenor's period and the first in the Non-Call period; operators need not know the layout, but it assumes monthly periods and products without them need separate handling; the user chose entry by period with no guessing.
- **Writing a check result with category 人工核對**: the progress page's check column would show it, but `check_result`'s category and file-name columns are meant for check results and would need a schema change; the backfill log keeps the trail for now, with a new Issue if needed.

### Consequences

- Products from unsupported issuers can be locked and observed; manually checked products are corrected afterwards under the locked-product rules.
- Whether the term sheet was really checked is the operator's responsibility: the window asks once more before writing, and the backfill log records who, when, and why.
- No new schema version is needed.
