"""In-memory demo dataset used when Google credentials are not yet configured."""

from copy import deepcopy

DEMO_CATEGORIES = [
    {"code": 1, "name": "Оренда і комунальні", "budget": 16500.0, "carryover": 0.0, "comment": "Вкл. нічну зарядку EV вдому"},
    {"code": 2, "name": "Телефони, підписки", "budget": 3700.0, "carryover": 0.0, "comment": ""},
    {"code": 3, "name": "Кіт", "budget": 5000.0, "carryover": 0.0, "comment": ""},
    {"code": 4, "name": "Їжа", "budget": 17000.0, "carryover": 0.0, "comment": ""},
    {"code": 5, "name": "Авто", "budget": 4000.0, "carryover": 0.0, "comment": ""},
    {"code": 6, "name": "Краса", "budget": 6000.0, "carryover": 0.0, "comment": ""},
    {"code": 7, "name": "Здоров'я", "budget": 10000.0, "carryover": 0.0, "comment": ""},
    {"code": 8, "name": "Шопінг", "budget": 6000.0, "carryover": 0.0, "comment": ""},
    {"code": 9, "name": "Речі для дому", "budget": 3000.0, "carryover": 0.0, "comment": ""},
    {"code": 10, "name": "Ресторани", "budget": 10000.0, "carryover": 0.0, "comment": ""},
    {"code": 11, "name": "Інші доходи", "budget": 0.0, "carryover": 0.0, "comment": ""},
    {"code": 12, "name": "Інше", "budget": 84800.0, "carryover": 0.0, "comment": ""},
]

DEMO_PERIODS = {
    "15.11.26": {
        "period_label": "15.11-14.12",
        "categories": deepcopy(DEMO_CATEGORIES),
        "transactions": [
            {"row": 3, "num": 1, "name": "Автокредит", "code": 12, "amount": 25000.0, "date": "2026-11-13", "subcategory": "Кредити та борги: Автокредит Kia (11 000/міс)"},
            {"row": 4, "num": 2, "name": "Шини кредит", "code": 5, "amount": 1850.0, "date": "2026-11-13", "subcategory": "Автомобіль (АЗС, шини, ТО та ремонти, публічні зарядки, мийки)"},
            {"row": 5, "num": 3, "name": "Комуналка", "code": 1, "amount": 3369.52, "date": "2026-11-13", "subcategory": "Житло: Комуналка (вкл. нічну зарядку EV вдому)"},
            {"row": 6, "num": 4, "name": "Інтернет", "code": 2, "amount": 369.0, "date": "2026-11-13", "subcategory": "Зв'язок, Інтернет та ІТ-підписки"},
            {"row": 12, "num": 10, "name": "Кросіки Modivo", "code": 8, "amount": 2825.49, "date": "2026-11-14", "subcategory": "Шопінг, одяг, взуття та аксесуари (вкл. Taksa)"},
            {"row": 13, "num": 11, "name": "Lacucina", "code": 10, "amount": 1300.0, "date": "2026-11-14", "subcategory": "Ресторани, фастфуд та доставка (McDonald's, Базилік, ТСБ)"},
            {"row": 16, "num": 14, "name": "АТБ їжа", "code": 4, "amount": 1004.23, "date": "2026-11-14", "subcategory": "Їжа додому та супермаркети (АТБ, Metro, Сільпо, Фора)"},
            {"row": 18, "num": 16, "name": "Netflix", "code": 2, "amount": 509.69, "date": "2026-11-15", "subcategory": "Зв'язок, Інтернет та ІТ-підписки"},
        ],
        "taxes": {"usd_rate": 45.3849, "total_tax": 14892.38},
    }
}

DEMO_SUMMARY = {
    "title": "ЗВЕДЕНА ФІНАНСОВА АНАЛІТИКА ДОХОДІВ ТА ВИТРАТ (ДЕМО)",
    "months": [
        {"period": "15.01 – 14.02.26", "tx_count": 130, "budget": 157000.0, "spent": 157042.78, "balance": -42.78, "taxes": 13465.44, "usd_rate": 43.1236},
        {"period": "15.02 – 14.03.26", "tx_count": 135, "budget": 117000.0, "spent": 120310.03, "balance": -3310.03, "taxes": 11648.74, "usd_rate": 42.9930},
        {"period": "15.03 – 14.04.26", "tx_count": 149, "budget": 132609.74, "spent": 134491.66, "balance": -1881.92, "taxes": 11859.45, "usd_rate": 44.1636},
        {"period": "15.04 – 14.05.26", "tx_count": 127, "budget": 146159.72, "spent": 146160.52, "balance": -0.80, "taxes": 11739.95, "usd_rate": 43.4997},
        {"period": "15.05 – 14.06.26", "tx_count": 156, "budget": 157108.54, "spent": 143454.34, "balance": 13654.20, "taxes": 11822.24, "usd_rate": 43.9569},
        {"period": "15.06 – 14.07.26", "tx_count": 138, "budget": 155180.36, "spent": 179777.84, "balance": -24597.48, "taxes": 11976.59, "usd_rate": 44.8144},
        {"period": "15.07 – 14.08.26", "tx_count": 119, "budget": 149719.74, "spent": 150350.89, "balance": -631.15, "taxes": 11988.99, "usd_rate": 44.8833},
        {"period": "15.08 – 14.09.26", "tx_count": 130, "budget": 162866.46, "spent": 162784.17, "balance": 82.29, "taxes": 12045.78, "usd_rate": 44.6988},
        {"period": "15.09 – 14.10.26", "tx_count": 116, "budget": 191686.10, "spent": 194287.80, "balance": -2601.70, "taxes": 12031.24, "usd_rate": 44.6180},
        {"period": "15.10 – 14.11.26*", "tx_count": 101, "budget": 138604.82, "spent": 161690.83, "balance": -23086.01, "taxes": 12096.42, "usd_rate": 44.9801},
    ],
}
