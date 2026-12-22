"""Polling, consecutive failure detection, separate demo alarms and deterministic rules."""
import copy
import ipaddress
import os
import re
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import psutil
from storage import stamp

METRIC_RULES = {
    "temp": ("CPU 溫度", 65, 75, "°C"),
    "cpu": ("CPU 使用率", 80, 95, "%"),
    "ram": ("記憶體使用率", 80, 95, "%"),
    "disk": ("磁碟使用率", 80, 95, "%"),
}
def read_metrics():
    temp=None
    try: temp=round(float(Path('/sys/class/thermal/thermal_zone0/temp').read_text())/1000,1)
    except (OSError, ValueError): pass
    return {"temp":temp,"cpu":round(psutil.cpu_percent(interval=.1),1),
            "ram":round(psutil.virtual_memory().percent,1),
            "disk":round(psutil.disk_usage('/').percent,1),
            "uptime":max(0,int(time.time()-psutil.boot_time()))}

def validate_target(name, host):
    name, host = str(name).strip(),str(host).strip()
    if not name or len(name)>60: raise ValueError("設備名稱需為 1～60 字元")
    try: ip=ipaddress.IPv4Address(host)
    except ValueError: raise ValueError("請輸入有效的 IPv4 位址（不接受網域或指令）") from None
    if ip.is_multicast or ip.is_unspecified or ip.is_reserved or ip.is_link_local or str(ip)=="255.255.255.255":
        raise ValueError("不支援此類型的 IP")
    return name,str(ip)

def ping_host(host):
    try:
        proc=subprocess.run(['ping','-n','-c','1','-W','1',host],capture_output=True,text=True,timeout=3,
                            env={**os.environ,'LC_ALL':'C'})
        if proc.returncode==0:
            found=re.search(r'time[=<]\s*([\d.]+)\s*ms',proc.stdout)
            return {"kind":"ok","latency":float(found.group(1)) if found else None}
        if proc.returncode==1: return {"kind":"timeout","latency":None}
        return {"kind":"error","latency":None,"error":(proc.stderr or "Ping 執行失敗").strip()[:160]}
    except subprocess.TimeoutExpired: return {"kind":"timeout","latency":None}
    except OSError as e: return {"kind":"error","latency":None,"error":str(e)[:160]}

def alarm(name,severity,detail):
    return {"name":name,"severity":severity,"detail":detail}

class Monitor:
    def __init__(self, store, indicator, interval=5, metrics_reader=read_metrics,pinger=ping_host, demo_seconds=45):
        self.store,self.indicator=store,indicator
        self.interval=max(2,min(60,int(interval)))
        self.metrics_reader,self.pinger=metrics_reader,pinger
        self.demo_seconds=demo_seconds
        self.lock=threading.RLock()
        self.stop_event=threading.Event()
        self.worker=None
        self.fails={}
        self.state={"at":None,"metrics":{},"targets":[],"error":None,"ping":None}
        self.demo=None
        self.mute_until=0
        self.last_prune=0

    def start(self):
        self.indicator.start()
        if not self.worker:
            self.worker=threading.Thread(target=self._loop,name="monitor",daemon=True);self.worker.start()

    def _loop(self):
        while not self.stop_event.is_set():
            t=time.monotonic()
            try: self.cycle()
            except Exception as e:
                # Do not turn an unavailable sensor into a false recovery.
                with self.lock:
                    self.state["error"]=str(e)[:200]
                    try: self._update_hardware()
                    except Exception: pass
                print("Monitor error:",e,flush=True)
            self.stop_event.wait(max(.2,self.interval-(time.monotonic()-t)))

    def cycle(self):
        metrics=self.metrics_reader()
        targets=self.store.targets()
        with ThreadPoolExecutor(max_workers=8) as pool:
            results=list(pool.map(lambda x:self.pinger(x['host']),targets))
        with self.lock:
            valid_ids={r['id'] for r in self.store.targets()}
            desired, preserve, rows, latencies = {}, [], [], []
            for name,(label,w,c,unit) in METRIC_RULES.items():
                val=metrics.get(name)
                if val is None: preserve.append('metric:'+name);continue
                if val>=w:
                    desired['metric:'+name]=alarm(label,"critical" if val>=c else "warning",f"{label} {val:.1f}{unit}（門檻 {w}/{c}）")
            for t,r in zip(targets,results):
                ident=t['id']
                if ident not in valid_ids: continue
                key=f"net:{ident}"
                kind=r['kind']; lat=r.get('latency')
                if kind=="ok":
                    self.fails[ident]=0
                    status="online"
                    if lat is not None:
                        latencies.append(lat)
                        if lat>=150:
                            status="slow"
                            desired[key]=alarm(t['name'],"warning",f"Ping 延遲 {lat:.1f} ms（門檻 150 ms）")
                elif kind=="timeout":
                    self.fails[ident]=self.fails.get(ident,0)+1
                    status="offline" if self.fails[ident]>=3 else "pending"
                    if status=="offline": desired[key]=alarm(t['name'],"critical",f"{t['host']} 連續 {self.fails[ident]} 次無回應")
                    else: preserve.append(key)
                else:
                    self.fails[ident]=0
                    status="error"
                    preserve.append(key)
                rows.append({**t,"status":status,"latency":lat,"failures":self.fails.get(ident,0),"error":r.get("error")})
            self.fails={i:n for i,n in self.fails.items() if i in valid_ids}
            # Targets that were added during collection await the next cycle.
            collected={r['id'] for r in rows}
            for t in self.store.targets():
                if t['id'] not in collected:
                    rows.append({**t,"status":"pending","latency":None,"failures":0,"error":None})
                    preserve.append(f"net:{t['id']}")
            mean=round(sum(latencies)/len(latencies),1) if latencies else None
            self.store.reconcile(desired,preserve=preserve)
            self.store.record(metrics,mean)
            self.state={"at":stamp(),"metrics":metrics,"targets":rows,"ping":mean,"error":None}
            if time.monotonic()-self.last_prune>3600:
                self.store.prune();self.last_prune=time.monotonic()
            self._update_hardware()

    def _update_hardware(self):
        if self.demo and self.demo["until"]<=time.monotonic():
            self.store.reconcile({},source="demo");self.demo=None
        alerts=self.store.events(active_only=True)
        measured = {t["id"]: t["status"] for t in self.state["targets"]}
        complete = (self.state["at"] and not self.state["error"]
                    and all(self.state["metrics"].get(key) is not None for key in METRIC_RULES)
                    and all(measured.get(t["id"]) == "online" for t in self.store.targets()))
        level="critical" if any(a['severity']=='critical' for a in alerts) else (
            "warning" if alerts else ("normal" if complete else "unknown"))
        token=tuple(sorted(a['id'] for a in alerts))
        self.indicator.set_state(level,time.monotonic()<self.mute_until,token)
        return alerts

    def snapshot(self):
        with self.lock:
            alerts=self._update_hardware()
            state=copy.deepcopy(self.state)
            sampled={r['id']:r for r in state['targets']}
            state['targets']=[sampled.get(t['id'],{**t,"status":"pending","latency":None,"failures":0,"error":None}) for t in self.store.targets()]
            demo=copy.deepcopy(self.demo)
            if demo: demo["remaining"]=max(0,int(demo.pop("until")-time.monotonic()))
            return {**state,"active":alerts,"hardware":self.indicator.status(),"demo":demo,
                    "mute_remaining":max(0,int(self.mute_until-time.monotonic())),"interval":self.interval}

    def demo_action(self, scenario):
        with self.lock:
            if scenario=="clear":
                self.demo=None;self.store.reconcile({},source="demo")
            else:
                options={
                  "offline":alarm("展示：設備斷線","critical","手動模擬連續三次 Ping 無回應；非真實斷線"),
                  "temperature":alarm("展示：CPU 高溫","warning","手動模擬 70°C；不代表實測 CPU 溫度"),
                }
                if scenario not in options: raise ValueError("未知展示情境")
                self.store.reconcile({},source="demo")
                self.store.reconcile({"demo:"+scenario:options[scenario]},source="demo")
                self.demo={"scenario":scenario,"until":time.monotonic()+self.demo_seconds,"detail":options[scenario]['detail']}
            self._update_hardware()

    def mute(self, enabled):
        with self.lock:
            self.mute_until=time.monotonic()+120 if enabled else 0
            self._update_hardware()

    def remove_target(self, ident):
        with self.lock:
            ok=self.store.remove_target(ident)
            self._update_hardware()
            return ok

    def stop(self):
        self.stop_event.set()
        if self.worker: self.worker.join(timeout=6)
        with self.lock:
            self.store.reconcile({},source="demo")
        self.indicator.stop()
