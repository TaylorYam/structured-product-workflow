"""UBS FCN_Stepdown 說明書內部規則（docs/checker/rules/ubs-stepdown-check-rules.md，workflow #641）。

沿用 UBS FCN 的說明書內部規則（`rules/ubs.py`；價格表與情境價格表沒有 KO 欄，表頭 % 不產生 KO 那一項，KO 條款沒有寫出
KO %）。每期 KO% 固定往下降、期別對齊配息表由範本辨識確認（每期 KO 表沒有日期，只有期別），和參考條件表逐期比由共用
`field.ko_levels` 負責。
"""

from __future__ import annotations

from . import ubs

ISSUER = ubs.ISSUER
REFERENCE_FIELDS = ubs.REFERENCE_FIELDS
NOT_COVERED = [
    *(x for x in ubs.NOT_COVERED if x["rule_id"] != "doc.template_variants"),
    {
        "rule_id": "doc.template_variants",
        "description": "只支援樣本的型態（KO 每日＋記憶式、Non-Call 1、KI 期末觀察、多標的、美元）：非記憶式、KO 每期觀察、"
        "Non-Call ≥ 2、KI 每日／每期觀察或無 KI、單一標的、美元以外的幣別、KO% 不是每期固定往下降、每期 KO 表寫「目標價格之N%」、"
        "價格表有 KO 欄、每期 KO 表期別和配息表對不上 → 範本不支援；舊版範本（「股權結構型債券」）不支援",
    },
]

run_all = ubs.run_all
