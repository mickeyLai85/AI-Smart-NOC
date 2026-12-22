"""Single-process Raspberry Pi dashboard. Start with python app.py, not a multi-worker server."""
import atexit
import csv
import io
import os
import secrets
import signal
from pathlib import Path
from flask import Flask, Response, jsonify, render_template, request
from dotenv import load_dotenv
from assistant_service import Assistant
from hardware import Indicator
from monitor import Monitor, METRIC_RULES, validate_target
from storage import Storage

BASE=Path(__file__).resolve().parent
load_dotenv(BASE/'.env')

def create_app(config=None, start=False, metrics_reader=None,pinger=None):
    cfg={
        "DB_PATH":str(BASE/'data'/'monitor.sqlite3'),
        "APP_USER":os.getenv("APP_USER","admin"),
        "APP_PASSWORD":os.getenv("APP_PASSWORD",""),
        "GPIO_MODE":os.getenv("GPIO_MODE","simulate"),
        "LED_PIN":int(os.getenv("LED_PIN","11")),
        "BUZZER_PIN":int(os.getenv("BUZZER_PIN","12")),
        "MONITOR_INTERVAL":int(os.getenv("MONITOR_INTERVAL","5")),
        "MAX_CONTENT_LENGTH":8192,
    }
    cfg.update(config or {})
    app=Flask(__name__)
    app.config.update(cfg)
    if not app.config["APP_PASSWORD"]:
        app.config["APP_PASSWORD"]=secrets.token_urlsafe(12)
        if start: print("本次啟動臨時登入密碼：",app.config["APP_PASSWORD"],flush=True)
    store=Storage(app.config["DB_PATH"])
    indicator=Indicator(app.config["GPIO_MODE"],app.config["LED_PIN"],app.config["BUZZER_PIN"])
    extras={}
    if metrics_reader: extras['metrics_reader']=metrics_reader
    if pinger: extras['pinger']=pinger
    monitor=Monitor(store,indicator,app.config["MONITOR_INTERVAL"],**extras)
    ai=Assistant(monitor,store)
    app.extensions.update(store=store,monitor=monitor,assistant=ai)
    if start: monitor.start()

    @app.before_request
    def protect():
        auth=request.authorization
        def eq(x,y): return secrets.compare_digest(str(x or '').encode(),str(y or '').encode())
        if not auth or auth.type.lower()!="basic" or not eq(auth.username,app.config["APP_USER"]) or not eq(auth.password,app.config["APP_PASSWORD"]):
            return Response("請輸入監控系統帳號及密碼。",401,{"WWW-Authenticate":'Basic realm="AI Smart NOC", charset="UTF-8"'},content_type="text/plain; charset=utf-8")
        # Requiring a custom header blocks cross-origin form POSTs. No CORS enabled.
        if request.method not in ("GET","HEAD","OPTIONS") and request.headers.get("X-NOC-Request")!="1":
            return jsonify(error="請從本系統的網頁送出操作"),403

    @app.after_request
    def headers(response):
        response.headers["Cache-Control"]="no-store"
        response.headers["X-Content-Type-Options"]="nosniff"
        response.headers["X-Frame-Options"]="DENY"
        response.headers["Referrer-Policy"]="no-referrer"
        response.headers["Content-Security-Policy"]="default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        return response

    def data():
        d=request.get_json(silent=True)
        if not isinstance(d,dict): raise ValueError("需要 JSON 物件")
        return d
    @app.errorhandler(ValueError)
    def bad(e): return jsonify(error=str(e)),400
    @app.errorhandler(413)
    def large(e): return jsonify(error="請求過大"),413

    @app.get("/")
    def index(): return render_template("index.html")

    @app.get("/api/status")
    def status(): return jsonify(**monitor.snapshot(), ai_configured=ai.configured, model=ai.model, rules=METRIC_RULES)

    @app.get("/api/history")
    def history():
        limit=request.args.get("limit",120,type=int) or 120
        return jsonify(samples=store.history(max(1,min(limit,720))))

    @app.get("/api/events")
    def events(): return jsonify(events=store.events(150))

    @app.post("/api/targets")
    def add_target():
        d=data()
        name,host=validate_target(d.get("name",""),d.get("host",""))
        return jsonify(id=store.add_target(name,host)),201

    @app.delete("/api/targets/<int:ident>")
    def delete_target(ident):
        if not monitor.remove_target(ident): return jsonify(error="目標不存在"),404
        return jsonify(ok=True)

    @app.post("/api/demo")
    def demo():
        monitor.demo_action(data().get("scenario"))
        return jsonify(ok=True)

    @app.post("/api/mute")
    def mute():
        enabled=data().get("enabled")
        if not isinstance(enabled,bool): raise ValueError("enabled 應為 true 或 false")
        monitor.mute(enabled);return jsonify(ok=True)

    @app.post("/api/assistant")
    def ask():
        q=data().get("question")
        if not isinstance(q,str) or not (1<=len(q.strip())<=500):
            raise ValueError("請輸入 1～500 字元問題")
        return jsonify(ai.ask(q.strip()))

    @app.get("/api/export")
    def export():
        kind=request.args.get("kind","events")
        if kind=="events":
            rows=store.events(5000)
            cols=['id','source','severity','name','detail','started','ended','ending_reason']
        elif kind=="samples":
            rows=store.history(10000)
            cols=['at','temp','cpu','ram','disk','ping']
        else: raise ValueError("匯出類型不正確")
        f=io.StringIO()
        w=csv.DictWriter(f,fieldnames=cols,extrasaction='ignore')
        w.writeheader()
        # Neutralize spreadsheet formula injection from configured names/details.
        for row in rows:
            w.writerow({k:("'"+v if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')) else v) for k,v in row.items()})
        return Response('\ufeff'+f.getvalue(),mimetype="text/csv",
                        headers={"Content-Disposition":f'attachment; filename="noc_{kind}.csv"'})
    return app

if __name__=="__main__":
    app=create_app(start=True)
    monitor=app.extensions["monitor"]
    atexit.register(monitor.stop)
    def terminate(*_): raise SystemExit(0)
    signal.signal(signal.SIGTERM,terminate)
    host=os.getenv("HOST","127.0.0.1")
    port=int(os.getenv("PORT","8080"))
    print("=== AI Smart NOC | N97141433 ===")
    print(f"Web: http://{host}:{port} | 帳號：{app.config['APP_USER']}")
    print("GPIO:",monitor.indicator.status()['reason'])
    print("Gemini:", "已設定（需實際查詢驗證）" if app.extensions['assistant'].configured else "未設定，可先測試監控")
    print("按 Ctrl+C 結束；只在可信任的區域網路使用。",flush=True)
    app.run(host=host,port=port,debug=False,use_reloader=False,threaded=True)
