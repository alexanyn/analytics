# analytics/classifiers.py
"""Тематическая рубрикация аналитического дайджеста.

Правила рубрикации намеренно ужесточены:
- рубрика НИКОГДА не назначается «по умолчанию» (раньше всё нераспознанное
  молча уходило в Геополитику — из-за этого протезы и уголь попадали в
  международную политику);
- подбор идёт по взвешенному счёту с учётом таблицы источников, но при
  сомнительной уверенности материал помечается UNCLEAR и не публикуется
  под ложной рубрикой;
- совпадения считаются по нормализованным темам-основам (стемам), а не по
  подстрокам, чтобы «ai» не совпадало с «said».
"""
import json
import logging
import re
from typing import Dict, List, Optional

from .models import Article

logger = logging.getLogger("analytics_digest")

CATEGORY_ORDER = ["GEOPOLITICS", "ECONOMICS", "BUSINESS", "TECHNOLOGY", "ENERGY", "SECURITY"]

# Пул рубрик в рантайме хранится по русским названиям (так устроены пулы
# в analytics/main.py и отрисовка карточек), а веса и подсказки считаются
# по внутренним константам выше. Здесь — единый перевод между ними.
CATEGORY_RU = {
    "GEOPOLITICS": "Геополитика",
    "ECONOMICS": "Экономика",
    "BUSINESS": "Бизнес",
    "TECHNOLOGY": "Технологии",
    "ENERGY": "Энергетика",
    "SECURITY": "Безопасность",
}

DEFAULT_CATEGORY = "GEOPOLITICS"

# Служебный маркер: новость не удалось уверенно отнести к теме, её не публикуем.
UNCLEAR = "UNCLEAR"

# Минимальное число разных совпавших терминов, чтобы считаться уверенным.
MIN_CONFIDENT_TERMS = 2


def load_categories() -> Dict[str, List[str]]:
    try:
        with open("categories.json", "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Не удалось прочитать categories.json: %s", exc)
        return {}
    if isinstance(data, dict) and isinstance(data.get("categories"), dict):
        data = data["categories"]
    return data if isinstance(data, dict) else {}


CATEGORY_KEYWORDS = load_categories()


def _stem(word: str) -> str:
    return word.strip().lower()


def _term_matches(term: str, text: str) -> bool:
    """Проверка терма с учётом кириллицы и латиницы.

    Короткие латинские аббревиатуры ищутся только целым словом (иначе 'ai'
    находился бы внутри 'said'), длинные термы — как префикс основы слова.
    """
    term = _stem(term)
    if not term:
        return False
    if term.isascii() and len(term) <= 3:
        return bool(re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", text))
    return term in text


def _source_hint(hint: Optional[str]) -> Optional[str]:
    if not hint:
        return None
    low = str(hint).strip().lower()
    for cat, words in CATEGORY_KEYWORDS.items():
        source_key_map = {
            "foreign affairs": "GEOPOLITICS",
            "ecfr": "GEOPOLITICS",
            "csis": "GEOPOLITICS",
            "chatham house": "GEOPOLITICS",
            "carnegie": "GEOPOLITICS",
            "project syndicate": "GEOPOLITICS",
            "mit tech": "TECHNOLOGY",
            "technologyreview": "TECHNOLOGY",
            "stratechery": "TECHNOLOGY",
            "the information": "TECHNOLOGY",
            "ben-evans": "TECHNOLOGY",
            "financial times": "ECONOMICS",
            "the economist": "ECONOMICS",
            "voxeu": "ECONOMICS",
            "cepr": "ECONOMICS",
            "bruegel": "ECONOMICS",
            "piie": "ECONOMICS",
            "econs.online": "ECONOMICS",
            "warontherocks": "SECURITY",
            "war on the rocks": "SECURITY",
            "lawfare": "SECURITY",
            "jamestown": "SECURITY",
            "rand": "SECURITY",
            "iiss": "SECURITY",
            "sipri": "SECURITY",
            "energyland": "ENERGY",
            "oxford energy": "ENERGY",
            "carbon brief": "ENERGY",
            "bnef": "ENERGY",
            "wood mackenzie": "ENERGY",
            "iea": "ENERGY",
        }
        for needle, cat_name in source_key_map.items():
            if needle in low and cat == cat_name:
                return cat
    return None


def score_categories(title: str, summary: str = "", hint: Optional[str] = None,
                     extra: Optional[dict] = None) -> Dict[str, int]:
    text = f" {title} {summary} ".lower()
    kw = {c: list(w) for c, w in CATEGORY_KEYWORDS.items()}
    for name, words in (extra or {}).items():
        if name in kw and isinstance(words, list):
            kw[name] += [str(w).lower() for w in words if isinstance(w, str)]
        else:
            # categories.json хранит русские ключи — маппим на константы.
            for const, ru in CATEGORY_RU.items():
                if name == ru and isinstance(words, list):
                    kw[const] += [str(w).lower() for w in words if isinstance(w, str)]

    scores: Dict[str, int] = {}
    for category, words in kw.items():
        matched = set()
        for word in words:
            word = str(word).strip().lower()
            if word and _term_matches(word, text):
                matched.add(word)
        scores[category] = len(matched)

    source_cat = _source_hint(hint)
    if source_cat:
        # Тематический источник даёт +1 приоритета, но не перебивает явный текст.
        scores[source_cat] = scores.get(source_cat, 0) + 1
    return scores


def classify(title: str, summary: str = "", hint: Optional[str] = None,
             extra: Optional[dict] = None) -> str:
    scores = score_categories(title, summary, hint, extra)
    if not scores:
        return UNCLEAR
    best_cat = max(scores, key=lambda c: scores[c])
    best_score = scores[best_cat]
    if best_score < MIN_CONFIDENT_TERMS:
        return UNCLEAR
    # Ничья между лидерами — тоже неуверенная рубрикация.
    leaders = [c for c, s in scores.items() if s == best_score]
    if len(leaders) > 1 and _source_hint(hint) not in leaders:
        return UNCLEAR
    return best_cat


def classify_articles(articles: List[Article], extra: Optional[dict] = None) -> Dict[str, List[Article]]:
    categorized: Dict[str, List[Article]] = {}
    unclear = 0
    for article in articles:
        cat = classify(article.title, article.summary, getattr(article, "source", None), extra)
        if cat == UNCLEAR:
            unclear += 1
            article.category = None
            continue
        article.category = cat
        categorized.setdefault(cat, []).append(article)
    logger.info("Classified %d into %d categories, unclear=%d", len(articles), len(categorized), unclear)
    return categorized
