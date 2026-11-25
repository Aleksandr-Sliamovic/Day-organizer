from . import albert_heijn, aldi, jumbo, lidl

# key -> module with a fetch() -> list[Deal]
STORES = {
    "ah": albert_heijn,
    "jumbo": jumbo,
    "lidl": lidl,
    "aldi": aldi,
}

NAMES = {"ah": "Albert Heijn", "jumbo": "Jumbo", "lidl": "Lidl", "aldi": "Aldi"}
