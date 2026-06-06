#!/usr/bin/env python3
"""Веб-интерфейс «День 4»: эксперимент с температурой DeepSeek.

Несколько задач × температуры (0 / 0.7 / 1.2). Для каждой задачи:
  • ответы на всех температурах (с повторами для оценки разнообразия);
  • таблица оценок: точность / креативность / разнообразие (LLM-судья) +
    авто-метрика разнообразия, токены, время;
  • рекомендованная температура для ЭТОЙ задачи.
В конце — общий вывод: какая температура для каких типов задач.

Всё логируется в консоль. Только стандартная библиотека Python 3.
Запуск:  python3 web.py  →  http://localhost:8000
"""

import json
import os
import time
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from core import load_dotenv
from temps import DEFAULT_TASKS, TEMPERATURES, run_experiment, save_report

HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8000"))

PAGE = """<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>DeepSeek — День 4: температура</title>
<style>
  body { font-family: system-ui, sans-serif; max-width: 1040px; margin: 26px auto;
         padding: 0 16px; background: #0f1117; color: #e6e6e6; }
  h1 { font-size: 1.35rem; } h2 { font-size: 1.08rem; margin: 26px 0 6px; }
  h3 { font-size: 1rem; margin: 18px 0 4px; }
  .hint { color: #8a8f98; font-size: .82rem; }
  input[type=text], textarea, select {
    width: 100%; box-sizing: border-box; padding: 8px; font-size: .92rem;
    border-radius: 8px; border: 1px solid #333; background: #1a1d27; color: #e6e6e6; }
  textarea { resize: vertical; margin-top: 4px; }
  .task { border: 1px solid #2a2d38; border-radius: 8px; padding: 10px 12px; margin-top: 10px; }
  .task .top { display: flex; gap: 8px; align-items: center; }
  .task .top input[type=text] { flex: 1; }
  .row { display: flex; gap: 16px; flex-wrap: wrap; align-items: end; margin-top: 14px; }
  .row > div { min-width: 160px; }
  button { padding: 10px 20px; font-size: 1rem; border: 0; border-radius: 8px;
           background: #4f7cff; color: #fff; cursor: pointer; }
  button.sec { background: #2a2d38; }
  button:disabled { opacity: .5; cursor: default; }
  #status { color: #8a8f98; margin-top: 12px; white-space: pre-wrap; }
  table { border-collapse: collapse; width: 100%; margin-top: 6px; font-size: .9rem; }
  th, td { border: 1px solid #2a2d38; padding: 7px 9px; text-align: left; vertical-align: top; }
  th { background: #1a1d27; color: #b9c0cc; } td.num { text-align: right; white-space: nowrap; }
  tr.best { background: #16241a; }
  details { margin-top: 8px; border: 1px solid #2a2d38; border-radius: 8px;
            background: #1a1d27; padding: 6px 10px; }
  details summary { cursor: pointer; }
  pre { white-space: pre-wrap; word-wrap: break-word; font-size: .84rem; line-height: 1.45; }
  .rec { margin: 8px 0; padding: 8px 12px; border-left: 3px solid #4f7cff; background: #161a24; }
  .err { color: #ff6b6b; }
</style>
</head>
<body>
  <h1>День 4 — влияние температуры (DeepSeek)</h1>
  <p class="hint">Каждая задача выполняется при temperature __TEMPS__.
    Сравнение по точности, креативности и разнообразию + рекомендация температуры.</p>

  <h2>Задачи</h2>
  <p class="hint">Отметьте нужные, отредактируйте или добавьте свои.</p>
  <div id="tasks"></div>
  <button class="sec" style="margin-top:10px" onclick="addTask()">+ Добавить задачу</button>

  <div class="row">
    <div>
      <label class="hint">Повторов на температуру (для разнообразия)</label>
      <select id="samples">
        <option value="1">1</option>
        <option value="2" selected>2</option>
        <option value="3">3</option>
      </select>
    </div>
    <div>
      <label class="hint"><input type="checkbox" id="judge" checked>
        Оценка судьёй + общий вывод</label>
    </div>
    <div><button id="send" onclick="run()">Запустить эксперимент</button></div>
  </div>

  <div id="status"></div>
  <div id="results"></div>

<script>
const DEFAULT_TASKS = __TASKS__;
const TEMPS = __TEMPS_JSON__;

function esc(s){ return (s ?? '').toString()
  .replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;'); }
function num(x){ return (x===null||x===undefined||x==='') ? '—' : x; }

function taskRow(t){
  const div = document.createElement('div');
  div.className = 'task';
  div.innerHTML =
    '<div class="top"><input type="checkbox" class="t-on"' + (t.on!==false?' checked':'') + '>' +
    '<input type="text" class="t-title" value="' + esc(t.title||'') + '" placeholder="Название задачи"></div>' +
    '<textarea class="t-prompt" rows="3" placeholder="Текст задачи">' + esc(t.prompt||'') + '</textarea>';
  return div;
}
function addTask(t){ document.getElementById('tasks').appendChild(taskRow(t||{title:'',prompt:'',on:true})); }
DEFAULT_TASKS.forEach(t => addTask({title:t.title, prompt:t.prompt, on:true}));

function collectTasks(){
  return [...document.querySelectorAll('#tasks .task')]
    .filter(d => d.querySelector('.t-on').checked)
    .map(d => ({ title: d.querySelector('.t-title').value.trim(),
                 prompt: d.querySelector('.t-prompt').value.trim() }))
    .filter(t => t.prompt);
}

async function run(){
  const tasks = collectTasks();
  const samples = parseInt(document.getElementById('samples').value, 10);
  const judge = document.getElementById('judge').checked;
  const status = document.getElementById('status');
  const results = document.getElementById('results');
  const btn = document.getElementById('send');

  if(!tasks.length){ status.textContent = 'Отметьте хотя бы одну задачу с текстом.'; return; }

  btn.disabled = true; results.innerHTML = '';
  const calls = tasks.length * TEMPS.length * samples + (judge ? tasks.length+1 : 0);
  status.textContent = 'Идёт эксперимент: ' + tasks.length + ' задач(и) × ' +
    TEMPS.length + ' темп. × ' + samples + ' повтор(ов) ≈ ' + calls +
    ' запрос(ов) к модели. Это может занять время…';

  try{
    const r = await fetch('/run', { method:'POST',
      headers:{'Content-Type':'application/json'},
      body: JSON.stringify({ tasks, samples, judge }) });
    const data = await r.json();
    if(!r.ok){ status.innerHTML = '<span class="err">Ошибка: '+esc(data.error)+'</span>'; return; }
    render(data);
    status.textContent = 'Готово.';
  }catch(e){ status.innerHTML = '<span class="err">Сетевая ошибка: '+esc(e)+'</span>'; }
  finally{ btn.disabled = false; }
}

function render(data){
  const results = document.getElementById('results');
  let html = '';

  for(const t of data.tasks){
    html += '<h2>'+esc(t.title)+'</h2>';
    if(t.recommended_temp!==null && t.recommended_temp!==undefined)
      html += '<div class="rec"><b>Рекомендуемая температура: '+esc(t.recommended_temp)+'</b>' +
        (t.reason ? ' — '+esc(t.reason) : '') + '</div>';
    else if(t.judge_raw)
      html += '<div class="rec">Судья (сырой ответ): <pre>'+esc(t.judge_raw)+'</pre></div>';

    html += '<table><thead><tr><th>Темп.</th><th>Точность</th><th>Креативность</th>' +
      '<th>Разнообразие (судья)</th><th>Авто-разнообр.</th><th>Токены (сред.)</th>' +
      '<th>Время, мс</th></tr></thead><tbody>';
    for(const pt of t.per_temp){
      const j = pt.judge || {};
      const best = (pt.temp===t.recommended_temp);
      html += '<tr'+(best?' class="best"':'')+'>' +
        '<td class="num">'+pt.temp+(best?' ⭐':'')+'</td>' +
        '<td class="num">'+num(j.accuracy)+'</td>' +
        '<td class="num">'+num(j.creativity)+'</td>' +
        '<td class="num">'+num(j.diversity)+'</td>' +
        '<td class="num">'+num(pt.diversity)+'</td>' +
        '<td class="num">'+num(pt.completion_tokens)+'</td>' +
        '<td class="num">'+num(pt.latency_ms)+'</td></tr>';
    }
    html += '</tbody></table>';

    for(const pt of t.per_temp){
      html += '<details><summary>Ответы при temperature = '+pt.temp+
        ' ('+pt.samples.length+' шт.)</summary>';
      pt.samples.forEach((s,i)=>{ html += '<h3>выборка '+(i+1)+'</h3><pre>'+esc(s)+'</pre>'; });
      html += '</details>';
    }
  }

  // Итоговый вывод
  const f = data.final && data.final.data;
  if(f){
    html += '<h2>Итоговый вывод: температура под тип задачи</h2>';
    if(Array.isArray(f.table) && f.table.length){
      html += '<table><thead><tr><th>Тип задачи</th><th>Температура</th><th>Примечание</th>' +
        '</tr></thead><tbody>';
      for(const row of f.table)
        html += '<tr><td>'+esc(num(row.task_type))+'</td>' +
          '<td class="num">'+esc(num(row.temperature))+'</td>' +
          '<td>'+esc(num(row.note))+'</td></tr>';
      html += '</tbody></table>';
    }
    if(f.general_rule) html += '<p><b>Правило:</b> '+esc(f.general_rule)+'</p>';
  } else if(data.final && data.final.raw){
    html += '<h2>Итоговый вывод</h2><pre>'+esc(data.final.raw)+'</pre>';
  }

  results.innerHTML = html;
}
</script>
</body>
</html>
"""

PAGE = (PAGE
        .replace("__TASKS__", json.dumps(DEFAULT_TASKS, ensure_ascii=False))
        .replace("__TEMPS_JSON__", json.dumps(TEMPERATURES))
        .replace("__TEMPS__", " / ".join(str(t) for t in TEMPERATURES)))


def log(msg):
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}", flush=True)


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, content_type="text/html; charset=utf-8"):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self._send(200, PAGE)
            log(f"GET {self.path} -> 200")
        else:
            self._send(404, "Not found")
            log(f"GET {self.path} -> 404")

    def do_POST(self):
        if self.path != "/run":
            self._send(404, "Not found")
            log(f"POST {self.path} -> 404")
            return
        length = int(self.headers.get("Content-Length", 0))
        try:
            p = json.loads(self.rfile.read(length) or "{}")
            raw_tasks = p.get("tasks") or []
            tasks = []
            for i, t in enumerate(raw_tasks):
                prompt = (t.get("prompt") or "").strip()
                if not prompt:
                    continue
                tasks.append({
                    "id": f"task{i + 1}",
                    "title": (t.get("title") or f"Задача {i + 1}").strip(),
                    "prompt": prompt,
                })
            if not tasks:
                raise ValueError("не передано ни одной задачи")
            samples = max(1, min(3, int(p.get("samples", 2))))
            judge = bool(p.get("judge", True))

            log(f"POST /run  задач={len(tasks)}  temps={TEMPERATURES}  "
                f"samples={samples}  judge={judge}")

            result = run_experiment(
                tasks, os.environ["DEEPSEEK_API_KEY"],
                temps=TEMPERATURES, samples=samples, judge=judge,
                on_log=lambda m: log("  " + m),
            )

            # Сводка в лог.
            for t in result["tasks"]:
                log(f"  итог «{t['title']}»: рекоменд. temp={t['recommended_temp']}")

            # Сохраняем отчёт (JSON + Markdown) на сервере.
            json_path, md_path = save_report(result)
            log(f"  отчёт сохранён: {json_path} | {md_path}")

            self._send(200, json.dumps(result, ensure_ascii=False),
                       "application/json; charset=utf-8")
            log(f"  -> 200  задач выполнено: {len(result['tasks'])}")
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")
            msg = f"HTTP {e.code} от API: {body}"
            self._send(500, json.dumps({"error": msg}, ensure_ascii=False),
                       "application/json; charset=utf-8")
            log(f"  -> ОШИБКА  {msg}")
        except Exception as e:
            self._send(500, json.dumps({"error": str(e)}, ensure_ascii=False),
                       "application/json; charset=utf-8")
            log(f"  -> ОШИБКА  {e}")

    def log_message(self, *args):
        pass


def main():
    load_dotenv()
    if not os.environ.get("DEEPSEEK_API_KEY"):
        raise SystemExit("Ошибка: не задан DEEPSEEK_API_KEY (см. .env.example).")
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Веб-интерфейс запущен:  http://{HOST}:{PORT}  (Ctrl+C для остановки)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nОстановлено.")
        server.shutdown()


if __name__ == "__main__":
    main()
