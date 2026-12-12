"""組裝文字模型共用的 JSON 物件格式。

主要內容：
- obj 以呼叫端提供的欄位規格建立物件格式。
- 物件規格要求所有列出的欄位並拒絕額外欄位。
關係：卡片設計、Podcast 分鏡、教材問答及研究載入此工具，各自定義欄位與內容檢查。
流程位置：各功能指定欄位 → 組成模型回應格式 → 隨請求送給模型。
"""


def obj(properties):
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }
