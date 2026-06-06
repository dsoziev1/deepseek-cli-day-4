#!/usr/bin/env python3
"""CLI-демо «День 4»: эксперимент с температурой по нескольким задачам.

Запуск:
    python3 cli.py                       # 3 задачи по умолчанию, temps 0/0.7/1.2
    python3 cli.py -s 1                   # 1 повтор на температуру (быстрее)
    python3 cli.py "Свой запрос"         # одна своя задача
    python3 cli.py --no-judge "..."      # без оценки судьёй
    python3 cli.py --no-save             # не сохранять отчёт в results/

Печатает по каждой задаче таблицу (точность/креативность/разнообразие, токены,
время), рекомендованную температуру и общий вывод в конце.
"""

import os
import sys

from core import load_dotenv
from temps import DEFAULT_TASKS, TEMPERATURES, run_experiment, save_report


def parse_args(argv):
    samples, judge, save, parts = 2, True, True, []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("-s", "--samples") and i + 1 < len(argv):
            samples = max(1, min(3, int(argv[i + 1])))
            i += 2
            continue
        if a == "--no-judge":
            judge = False
            i += 1
            continue
        if a == "--no-save":
            save = False
            i += 1
            continue
        parts.append(a)
        i += 1
    if parts:
        tasks = [{"id": "custom", "title": "Своя задача", "prompt": " ".join(parts)}]
    else:
        tasks = DEFAULT_TASKS
    return tasks, samples, judge, save


def main():
    load_dotenv()
    api_key = os.environ.get("DEEPSEEK_API_KEY")
    if not api_key:
        sys.exit("Ошибка: не задан DEEPSEEK_API_KEY (см. .env.example).")

    tasks, samples, judge, save = parse_args(sys.argv[1:])
    print(f"\nЗАДАЧ: {len(tasks)}  ТЕМПЕРАТУРЫ: {TEMPERATURES}  "
          f"ПОВТОРОВ: {samples}  СУДЬЯ: {judge}\n")

    result = run_experiment(tasks, api_key, temps=TEMPERATURES,
                            samples=samples, judge=judge,
                            on_log=lambda m: print("  ·", m))

    for t in result["tasks"]:
        print("\n" + "=" * 74)
        print(f"ЗАДАЧА: {t['title']}")
        print("-" * 74)
        hdr = f"{'темп':>5}{'точн':>7}{'креат':>7}{'разнобр':>9}{'авто':>7}{'токены':>8}{'мс':>8}"
        print(hdr)
        for pt in t["per_temp"]:
            j = pt.get("judge") or {}
            star = " *" if pt["temp"] == t["recommended_temp"] else ""
            print(
                f"{pt['temp']:>5}"
                f"{str(j.get('accuracy', '—')):>7}"
                f"{str(j.get('creativity', '—')):>7}"
                f"{str(j.get('diversity', '—')):>9}"
                f"{str(pt['diversity']):>7}"
                f"{str(pt['completion_tokens']):>8}"
                f"{str(pt['latency_ms']):>8}{star}"
            )
        if t["recommended_temp"] is not None:
            print(f"  → рекомендуемая температура: {t['recommended_temp']} — {t['reason']}")

    final = result.get("final")
    if final and final.get("data"):
        d = final["data"]
        print("\n" + "=" * 74)
        print("ИТОГОВЫЙ ВЫВОД: температура под тип задачи")
        print("-" * 74)
        for row in d.get("table", []):
            print(f"  {str(row.get('task_type'))[:40]:<40} temp={row.get('temperature')}"
                  f"  — {row.get('note')}")
        print(f"\nПравило: {d.get('general_rule')}")
    elif final and final.get("raw"):
        print("\nИТОГОВЫЙ ВЫВОД:\n" + final["raw"])

    if save:
        json_path, md_path = save_report(result)
        print("\n" + "=" * 74)
        print(f"Отчёт сохранён:\n  {json_path}\n  {md_path}")


if __name__ == "__main__":
    main()
