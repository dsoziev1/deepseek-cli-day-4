#!/usr/bin/env python3
"""Ядро запроса к DeepSeek LLM API (День 4).

Тонкий клиент к OpenAI-совместимому API DeepSeek. День 4 исследует параметр
`temperature` (см. temps.py): один запрос гоняется при разных температурах,
а ответы сравниваются. Здесь — только транспорт и логирование; передача
`temperature` в тело запроса поддерживается ниже в ask_llm().

Только стандартная библиотека Python 3.
"""

import json
import os
import time
import urllib.error
import urllib.request

API_URL = "https://api.deepseek.com/chat/completions"


def _log_llm(label, data, api_key=None):
    """Лог запроса/ответа DeepSeek в консоль. Ключ НИКОГДА не печатается.

    Тело запроса не содержит ключ (он только в заголовке Authorization),
    но на всякий случай делаем защитную редакцию api_key -> ***.
    Отключается переменной окружения LOG_LLM=0.
    """
    if os.environ.get("LOG_LLM", "1").lower() not in ("1", "true", "yes", "on"):
        return
    text = json.dumps(data, ensure_ascii=False, indent=2)
    if api_key:
        text = text.replace(api_key, "***")
    print(f"[{time.strftime('%H:%M:%S')}] DeepSeek {label}:\n{text}", flush=True)


def load_dotenv(path=".env"):
    """Простейший разбор .env: KEY=value построчно (без внешних библиотек)."""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip().strip("'\""))


# Загружаем .env до чтения настроек, чтобы файл влиял на модель и лимиты.
load_dotenv()

MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")
# Страховка на размер запроса (~4 символа на токен). Задачи дня 4 короткие,
# но к ним добавляется промпт судьи с вложенными ответами — лимит щедрый.
MAX_INPUT_TOKENS = int(os.environ.get("MAX_INPUT_TOKENS", "8000"))


def estimate_tokens(text):
    """Грубая оценка числа токенов (~4 символа на токен)."""
    return max(1, (len(text) + 3) // 4)


def ask_llm(
    prompt,
    api_key,
    system=None,
    max_tokens=None,
    temperature=None,
):
    """Отправляет один запрос в LLM и возвращает (текст_ответа, метаданные).

    meta содержит finish_reason, usage и latency_ms (время ответа) —
    это и есть «измеримые» поля для сравнения температур в дне 4.
    """
    tokens = estimate_tokens((system or "") + " " + prompt)
    if tokens > MAX_INPUT_TOKENS:
        raise ValueError(
            f"Запрос слишком длинный: ~{tokens} токенов, "
            f"лимит {MAX_INPUT_TOKENS}. Сократите текст."
        )

    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    body = {"model": MODEL, "messages": messages, "stream": False}
    if max_tokens is not None:
        body["max_tokens"] = max_tokens
    if temperature is not None:
        body["temperature"] = temperature

    # Лог исходящего запроса (тело без ключа — он только в заголовке).
    _log_llm("REQUEST", body, api_key)

    request = urllib.request.Request(
        API_URL,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )

    started = time.time()
    with urllib.request.urlopen(request, timeout=120) as response:
        data = json.loads(response.read().decode("utf-8"))
    latency_ms = int((time.time() - started) * 1000)

    choice = data["choices"][0]
    meta = {
        "finish_reason": choice.get("finish_reason"),
        "usage": data.get("usage", {}),
        "latency_ms": latency_ms,
    }
    content = choice["message"]["content"]

    # Лог ответа от модели.
    _log_llm("RESPONSE", {"content": content, **meta}, api_key)

    return content, meta
