# analytics/senders.py
"""Низкоуровневая отправка в Telegram.

Модуль намеренно не зависит от formatters/models: им пользуются и
основной дайджест (analytics.main), и алерты (analytics.metrics).
Раньше здесь были импорты несуществующих функций, из-за чего модуль
не импортировался вовсе, а диагностика отправки никогда не попадала
в лог.
"""
import time
import logging
from typing import List

import requests

logger = logging.getLogger("analytics_digest")

CHUNK_LIMIT = 32000


def _pack_lines_into_chunks(text: str, limit: int = CHUNK_LIMIT) -> List[str]:
    lines = text.split("\n")
    chunks = []
    current = []
    for line in lines:
        if len(line) > limit:
            line = line[: limit - 3] + "..."
        if current and len("\n".join(current + [line])) > limit:
            chunks.append("\n".join(current))
            current = []
        current.append(line)
    if current:
        chunks.append("\n".join(current))
    return chunks


def _send_one_chunk(chat_id, chunk, token: str) -> bool:
    """Отправляет один чанк и подтверждает успех по ответу API."""
    if not chunk or not chunk.strip():
        return False
    html_for_api = chunk.replace("\n", "<br>")
    url = f"https://api.telegram.org/bot{token}/sendRichMessage"
    payload = {"chat_id": chat_id, "rich_message": {"html": html_for_api}}
    max_retries = 3
    for attempt in range(max_retries):
        try:
            response = requests.post(url, json=payload, timeout=30)
            try:
                data = response.json()
            except ValueError:
                wait_time = 5 * (attempt + 1)
                logger.warning(f"Telegram нераспознаваемый ответ, ждём {wait_time}с...")
                time.sleep(wait_time)
                continue
            if response.status_code == 200 and data.get("ok"):
                result = data.get("result") if isinstance(data.get("result"), dict) else {}
                message_id = result.get("message_id", "?")
                returned_chat = result.get("chat") if isinstance(result.get("chat"), dict) else {}
                chat_type = returned_chat.get("type", "?")
                logger.info(
                    "Telegram API подтвердил отправку: message_id=%s, chat_type=%s, chars=%d",
                    message_id, chat_type, len(chunk),
                )
                return True
            if response.status_code == 429:
                retry_after = data.get("parameters", {}).get("retry_after", 5)
                wait_time = min(retry_after, 60)
                logger.warning(f"Rate limit, ждём {wait_time}с...")
                time.sleep(wait_time)
                continue
            if response.status_code >= 500:
                wait_time = min(5 * (2 ** attempt), 30)
                logger.warning(f"Серверная ошибка {response.status_code}, ждём {wait_time}с...")
                time.sleep(wait_time)
                continue
            logger.error(
                "Telegram ошибка %s: %s",
                response.status_code,
                data.get("description", data),
            )
            return False
        except requests.exceptions.Timeout:
            wait_time = 5 * (attempt + 1)
            logger.warning(f"Timeout, ждём {wait_time}с...")
            time.sleep(wait_time)
            continue
        except requests.exceptions.RequestException as e:
            wait_time = 3 * (attempt + 1)
            logger.warning(f"Сетевая ошибка (попытка {attempt + 1}/{max_retries}): {e}")
            if attempt < max_retries - 1:
                time.sleep(wait_time)
            continue
    logger.error("Telegram API не подтвердил отправку чанка после %d попыток", max_retries)
    return False


def send_html(html: str, token: str, chat_id: str) -> bool:
    """Отправляет готовый HTML, разбивая его по лимиту Telegram."""
    if not html.strip():
        return False
    chunks = [html] if len(html) <= CHUNK_LIMIT else _pack_lines_into_chunks(html)
    all_ok = True
    for i, chunk in enumerate(chunks):
        if i > 0:
            time.sleep(1)
        ok = _send_one_chunk(chat_id, chunk, token)
        all_ok = ok and all_ok
    if not all_ok:
        logger.error("Часть чанков не подтверждена Telegram API")
    return all_ok
