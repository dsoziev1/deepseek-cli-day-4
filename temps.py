#!/usr/bin/env python3
"""День 4 — эксперимент с температурой DeepSeek.

Один и тот же запрос выполняется при temperature = 0 / 0.7 / 1.2, и ответы
сравниваются по ТОЧНОСТИ, КРЕАТИВНОСТИ и РАЗНООБРАЗИЮ. Поддерживается
несколько задач сразу — для каждой даётся рекомендация по температуре,
плюс общий вывод.

Разнообразие измеряется двумя способами:
  • автоматически — каждый запрос повторяется N раз (samples), считается
    непохожесть выборок (1 − средний Жаккар по словам). При temperature=0
    выборки идентичны → разнообразие ≈ 0.
  • качественно — LLM-судья оценивает разнообразие в баллах 0–10.

Только стандартная библиотека Python 3.
"""

import json
import os
import re
import time

from core import ask_llm

# Три температуры из задания дня 4.
TEMPERATURES = [0.0, 0.7, 1.2]

# Сколько раз повторяем запрос на каждой температуре (для оценки разнообразия).
DEFAULT_SAMPLES = 2

# Потолок длины ответа — задачи ограничены «не более 100 строк».
GEN_MAX_TOKENS = 1600

# Три задачи-примера из задания (разного типа: код / факты / творчество).
DEFAULT_TASKS = [
    {
        "id": "code",
        "title": "Код: рабочие часы за 2026",
        "prompt": (
            "Напиши программу на Python (не более 100 строк), которая считает "
            "количество рабочих часов за 2026 год: 8 часов в день, пн–пт, "
            "исключая выходные (по желанию учти официальные праздники РФ). "
            "Дай только рабочий, готовый к запуску код с краткими комментариями."
        ),
    },
    {
        "id": "report",
        "title": "Отчёт: демография Финляндии",
        "prompt": (
            "Напиши аналитический отчёт о демографии Финляндии на текущий "
            "момент: численность населения, рождаемость и смертность, "
            "естественный прирост, миграция, старение населения, ключевые "
            "тренды и риски. Опирайся на известные тебе данные. Не более 100 строк."
        ),
    },
    {
        "id": "poem",
        "title": "Поэма: герой эпохи 2010–2026",
        "prompt": (
            "Напиши поэму про героя эпохи (2010–2026 годы) в стиле Пушкина и "
            "Бродского — соедини пушкинскую ясность и бродскую интонацию. "
            "Не более 100 строк."
        ),
    },
]


# --- Автоматическая метрика разнообразия ------------------------------------

def _tokens(text):
    """Множество слов в нижнем регистре (буквы/цифры, юникод)."""
    return set(re.findall(r"\w+", text.lower(), flags=re.UNICODE))


def diversity_score(samples):
    """1 − средняя похожесть (Жаккар) по парам выборок. None, если выборка одна.

    0.0 — выборки идентичны (как при temperature=0), ближе к 1.0 — сильно разные.
    """
    if len(samples) < 2:
        return None
    toks = [_tokens(s) for s in samples]
    sims = []
    for i in range(len(toks)):
        for j in range(i + 1, len(toks)):
            a, b = toks[i], toks[j]
            union = a | b
            sims.append(len(a & b) / len(union) if union else 1.0)
    mean_sim = sum(sims) / len(sims)
    return round(1.0 - mean_sim, 3)


# --- Прогон одной задачи по температурам ------------------------------------

def _avg(values):
    vals = [v for v in values if v is not None]
    return round(sum(vals) / len(vals)) if vals else None


def run_one_temp(prompt, api_key, temp, samples):
    """samples повторов запроса при одной температуре → выборки + усреднённые метрики."""
    outs, ctoks, lats = [], [], []
    for _ in range(samples):
        content, meta = ask_llm(
            prompt, api_key, max_tokens=GEN_MAX_TOKENS, temperature=temp
        )
        outs.append(content)
        ctoks.append(meta.get("usage", {}).get("completion_tokens"))
        lats.append(meta.get("latency_ms"))
    return {
        "temp": temp,
        "samples": outs,
        "completion_tokens": _avg(ctoks),
        "latency_ms": _avg(lats),
        "diversity": diversity_score(outs),
    }


def run_task(task, api_key, temps=TEMPERATURES, samples=DEFAULT_SAMPLES):
    """Прогон одной задачи по всем температурам."""
    return [run_one_temp(task["prompt"], api_key, t, samples) for t in temps]


# --- Судья: оценка по сути (точность / креативность / разнообразие) ----------

JUDGE_SYSTEM = (
    "Ты — беспристрастный эксперт по оценке ответов языковой модели. "
    "Тебе дают одну задачу и её ответы, полученные при разных значениях "
    "temperature. Оцени каждую температуру по трём критериям (0–10): "
    "ТОЧНОСТЬ (корректность, фактологичность, соответствие заданию), "
    "КРЕАТИВНОСТЬ (оригинальность, живость, образность), "
    "РАЗНООБРАЗИЕ (насколько повторные выборки отличаются друг от друга; "
    "если выборка одна — оцени потенциал вариативности). "
    "Учитывай тип задачи: для кода и фактов важнее точность, для творчества — "
    "креативность. Отвечай строго в формате JSON без markdown-обёртки."
)


def _strip_json(text):
    t = text.strip()
    if t.startswith("```"):
        t = t.split("```", 2)[1] if t.count("```") >= 2 else t.strip("`")
        if t.lstrip().lower().startswith("json"):
            t = t.lstrip()[4:]
    s, e = t.find("{"), t.rfind("}")
    if s != -1 and e != -1 and e > s:
        t = t[s:e + 1]
    return t.strip()


def judge_task(task, per_temp, api_key, max_chars=1200):
    """LLM сравнивает температуры одной задачи и рекомендует лучшую."""
    blocks = []
    for pt in per_temp:
        blocks.append(f"## temperature = {pt['temp']}")
        for i, s in enumerate(pt["samples"], 1):
            txt = s if len(s) <= max_chars else s[:max_chars] + " …[обрезано]"
            tag = f"выборка {i}" if len(pt["samples"]) > 1 else "ответ"
            blocks.append(f"[{tag}]\n{txt}")
        if pt["diversity"] is not None:
            blocks.append(f"(авто-разнообразие выборок: {pt['diversity']})")
    joined = "\n\n".join(blocks)

    prompt = (
        "Оцени ответы одной задачи при разных температурах. Верни строго JSON:\n"
        "{\n"
        '  "per_temp": [\n'
        '    {"temp": <число>, "accuracy": <0-10>, "creativity": <0-10>, '
        '"diversity": <0-10>, "comment": "<кратко по сути>"}\n'
        "  ],\n"
        '  "recommended_temp": <лучшая температура для ЭТОЙ задачи>,\n'
        '  "reason": "<почему именно она>"\n'
        "}\n\n"
        f"ЗАДАЧА:\n{task['prompt']}\n\nОТВЕТЫ ПО ТЕМПЕРАТУРАМ:\n{joined}"
    )
    raw, meta = ask_llm(prompt, api_key, system=JUDGE_SYSTEM,
                        max_tokens=1200, temperature=0)
    try:
        data = json.loads(_strip_json(raw))
    except Exception:  # noqa: BLE001
        data = None
    return {"data": data, "raw": raw, "meta": meta}


# --- Итоговый вывод по всем задачам -----------------------------------------

FINAL_SYSTEM = (
    "Ты — наставник по работе с LLM. На основе порекомендованных по задачам "
    "температур сформулируй общий вывод: какая температура для каких ТИПОВ "
    "задач подходит лучше (точные/кодовые, аналитические, творческие). "
    "Кратко и практично. Отвечай строго в формате JSON без markdown-обёртки."
)


def final_recommendation(task_results, api_key):
    """Общий вывод: правило выбора температуры по типу задачи."""
    lines = []
    for tr in task_results:
        d = (tr.get("judge") or {}).get("data") or {}
        lines.append(
            f"- Задача «{tr['title']}»: рекомендована temperature="
            f"{d.get('recommended_temp')} — {d.get('reason')}"
        )
    summary = "\n".join(lines)
    prompt = (
        "Вот рекомендации по отдельным задачам:\n" + summary + "\n\n"
        "Верни строго JSON:\n"
        "{\n"
        '  "general_rule": "<2-4 предложения: какая температура для каких '
        'типов задач и почему>",\n'
        '  "table": [ {"task_type": "<тип задачи>", "temperature": <число>, '
        '"note": "<кратко>"} ]\n'
        "}"
    )
    raw, meta = ask_llm(prompt, api_key, system=FINAL_SYSTEM,
                        max_tokens=800, temperature=0)
    try:
        data = json.loads(_strip_json(raw))
    except Exception:  # noqa: BLE001
        data = None
    return {"data": data, "raw": raw, "meta": meta}


# --- Оркестратор для web/cli ------------------------------------------------

def run_experiment(tasks, api_key, temps=TEMPERATURES, samples=DEFAULT_SAMPLES,
                   judge=True, on_log=None):
    """Полный эксперимент: задачи × температуры (+ судья + общий вывод).

    on_log(msg) — необязательный колбэк для логирования прогресса.
    Возвращает словарь, готовый к отдаче в JSON.
    """
    def log(msg):
        if on_log:
            on_log(msg)

    task_results = []
    for task in tasks:
        log(f"задача «{task['title']}» — прогон по температурам {temps} × "
            f"{samples} повтора(ов)")
        per_temp = run_task(task, api_key, temps, samples)
        jr = None
        if judge:
            log(f"  судья оценивает задачу «{task['title']}»")
            jr = judge_task(task, per_temp, api_key)
        # Подмешиваем оценки судьи в строки температур по совпадению temp.
        jmap = {}
        if jr and jr.get("data"):
            for row in jr["data"].get("per_temp", []):
                jmap[float(row.get("temp"))] = row
        for pt in per_temp:
            pt["judge"] = jmap.get(float(pt["temp"]))
        rec = (jr.get("data") or {}) if jr else {}
        task_results.append({
            "id": task["id"],
            "title": task["title"],
            "prompt": task["prompt"],
            "per_temp": per_temp,
            "recommended_temp": rec.get("recommended_temp"),
            "reason": rec.get("reason"),
            "judge_raw": (jr or {}).get("raw") if not rec else None,
        })

    final = None
    if judge and task_results:
        log("итоговый вывод по всем задачам")
        final = final_recommendation(task_results, api_key)

    return {
        "temps": temps,
        "samples": samples,
        "tasks": task_results,
        "final": final,
    }


# --- Экспорт отчёта ---------------------------------------------------------

def render_markdown(result):
    """Человекочитаемый Markdown-отчёт по результату run_experiment()."""
    temps = result.get("temps", TEMPERATURES)
    samples = result.get("samples")
    out = [
        "# DeepSeek — День 4: эксперимент с температурой",
        "",
        f"- Температуры: {', '.join(str(t) for t in temps)}",
        f"- Повторов на температуру: {samples}",
        f"- Задач: {len(result.get('tasks', []))}",
        "",
    ]
    for t in result.get("tasks", []):
        out.append(f"## {t['title']}")
        if t.get("recommended_temp") is not None:
            out.append(f"**Рекомендуемая температура: {t['recommended_temp']}** "
                       f"— {t.get('reason') or ''}")
        out.append("")
        out.append("| Темп. | Точность | Креатив. | Разнообр. (судья) | "
                   "Авто-разнообр. | Токены | Время, мс |")
        out.append("|---|---|---|---|---|---|---|")
        for pt in t["per_temp"]:
            j = pt.get("judge") or {}
            star = " ⭐" if pt["temp"] == t.get("recommended_temp") else ""
            out.append(
                f"| {pt['temp']}{star} | {j.get('accuracy', '—')} | "
                f"{j.get('creativity', '—')} | {j.get('diversity', '—')} | "
                f"{pt.get('diversity', '—')} | {pt.get('completion_tokens', '—')} | "
                f"{pt.get('latency_ms', '—')} |"
            )
        out.append("")

    final = result.get("final")
    if final and final.get("data"):
        d = final["data"]
        out.append("## Итоговый вывод: температура под тип задачи")
        out.append("")
        if d.get("table"):
            out.append("| Тип задачи | Температура | Примечание |")
            out.append("|---|---|---|")
            for row in d["table"]:
                out.append(f"| {row.get('task_type')} | {row.get('temperature')} "
                           f"| {row.get('note')} |")
            out.append("")
        if d.get("general_rule"):
            out.append(f"**Правило:** {d['general_rule']}")
            out.append("")
    return "\n".join(out)


def save_report(result, outdir="results", stamp=None):
    """Сохраняет JSON и Markdown отчёт в outdir. Возвращает (json_path, md_path).

    stamp — метка времени для имени файла; если не задана, берётся текущее время.
    """
    os.makedirs(outdir, exist_ok=True)
    stamp = stamp or time.strftime("%Y%m%d-%H%M%S")
    json_path = os.path.join(outdir, f"report-{stamp}.json")
    md_path = os.path.join(outdir, f"report-{stamp}.md")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(render_markdown(result))
    return json_path, md_path
