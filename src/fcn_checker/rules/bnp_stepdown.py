"""BNP FCN_Stepdown 說明書內部規則（docs/checker/rules/bnp-stepdown-check-rules.md，workflow #642）。

沿用 BNP FCN 的說明書內部規則（`rules/bnp.py`：月配息率推算、名稱與幣別一致、天期、KO 觀察方式與記憶式、贖回金額、日期表、
基本公開說明書、頁首；情境 `rules/bnp_scenario.py`）。第 11 項標的表與第 18 項重印表沒有自動提前贖回價格列，價格推算與重印表
不產生 KO 那一項。每期 KO% 固定往下降、每期都有自動提前贖回評價日由範本辨識確認，和參考條件表逐期比由共用 `field.ko_levels`、
`field.ko_step_pct` 負責。
"""

from __future__ import annotations

from . import bnp

ISSUER = bnp.ISSUER
REFERENCE_FIELDS = bnp.REFERENCE_FIELDS
NOT_COVERED = [
    *(x for x in bnp.NOT_COVERED if x["rule_id"] != "doc.template_variants"),
    {
        "rule_id": "doc.template_variants",
        "description": "只支援樣本的型態（KO 每期觀察＋記憶式、Non-Call 1、KI 期末觀察、多標的、南非幣）：KO 每日觀察、非記憶式、"
        "Non-Call ≥ 2、KI 每日／每期觀察或無 KI、單一標的、南非幣以外的幣別、KO% 不是每期固定往下降、第 11 項標的表有"
        "自動提前贖回價格列 → 範本不支援",
    },
]

run_all = bnp.run_all
