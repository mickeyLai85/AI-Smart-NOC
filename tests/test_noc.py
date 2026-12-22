import base64
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

from app import create_app
from monitor import validate_target,ping_host
from storage import Storage

AUTH={"Authorization":"Basic "+base64.b64encode(b"test:secret").decode(),"X-NOC-Request":"1"}

class TestNOC(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.metrics={"temp":44.3,"cpu":12,"ram":31,"disk":40,"uptime":100}
        self.ping={"kind":"ok","latency":3.5}
        self.app=create_app({"TESTING":True,"DB_PATH":str(Path(self.tmp.name)/"test.sqlite3"),
                             "APP_USER":"test","APP_PASSWORD":"secret","GPIO_MODE":"simulate"},
                            metrics_reader=lambda:dict(self.metrics),pinger=lambda _:dict(self.ping))
        self.client=self.app.test_client()
        self.monitor=self.app.extensions["monitor"];self.store=self.app.extensions["store"]
        self.app.extensions["assistant"].key=""
        self.monitor.cycle()
    def tearDown(self):
        self.monitor.stop();self.tmp.cleanup()
    def get(self,p):return self.client.get(p,headers=AUTH)
    def post(self,p,json):return self.client.post(p,json=json,headers=AUTH)
    def test_auth(self):
        self.assertEqual(self.client.get("/api/status").status_code,401)
        self.assertEqual(self.client.post("/api/demo",json={"scenario":"offline"},
            headers={"Authorization":AUTH["Authorization"]}).status_code,403)
        self.assertEqual(self.get("/").status_code,200)
    def test_normal_metrics(self):
        s=self.get("/api/status").json
        self.assertEqual(s["metrics"]["temp"],44.3)
        self.assertEqual(s["hardware"]["level"],"normal")
        self.assertEqual(s["targets"][0]["status"],"online")
        self.assertEqual(self.get("/api/history").json["samples"][-1]["ping"],3.5)
    def test_three_failures_and_recovery(self):
        self.ping={"kind":"timeout","latency":None}
        for _ in range(2):
            self.monitor.cycle()
            self.assertEqual(self.get("/api/status").json["targets"][0]["status"],"pending")
            self.assertEqual(len(self.store.events(active_only=True)),0)
        self.monitor.cycle()
        self.assertEqual(self.get("/api/status").json["hardware"]["level"],"critical")
        self.monitor.cycle()
        events=self.store.events()
        self.assertEqual(len(events),1)
        self.ping={"kind":"ok","latency":6.0}
        self.monitor.cycle()
        self.assertIsNotNone(self.store.events()[0]["ended"])
        self.assertEqual(self.get("/api/status").json["hardware"]["level"],"normal")
    def test_measurement_error_not_offline(self):
        self.ping={"kind":"error","latency":None,"error":"ping missing"}
        for _ in range(4):self.monitor.cycle()
        s=self.get("/api/status").json
        self.assertEqual(s["targets"][0]["status"],"error")
        self.assertEqual(len(s["active"]),0)
    def test_temp_levels_and_missing(self):
        self.metrics["temp"]=70
        self.monitor.cycle()
        self.assertEqual(self.get("/api/status").json["hardware"]["level"],"warning")
        self.metrics["temp"]=78
        self.monitor.cycle()
        self.assertEqual(self.get("/api/status").json["hardware"]["level"],"critical")
        self.metrics["temp"]=None;self.monitor.cycle()
        self.assertEqual(self.get("/api/status").json["hardware"]["level"],"critical")
        self.metrics["temp"]=40;self.monitor.cycle()
        self.assertEqual(self.get("/api/status").json["hardware"]["level"],"normal")
    def test_demo_is_separate_and_mute(self):
        self.assertEqual(self.post("/api/demo",{"scenario":"temperature"}).status_code,200)
        s=self.get("/api/status").json
        self.assertEqual(s["metrics"]["temp"],44.3)
        self.assertEqual(s["active"][0]["source"],"demo")
        self.assertEqual(s["hardware"]["level"],"warning")
        self.post("/api/mute",{"enabled":True})
        self.assertTrue(self.get("/api/status").json["hardware"]["muted"])
        self.post("/api/demo",{"scenario":"clear"})
        self.assertEqual(len(self.store.events(active_only=True)),0)
        self.assertTrue(all(x["temp"]==44.3 for x in self.store.history()))
    def test_demo_expiry(self):
        self.post("/api/demo",{"scenario":"offline"})
        self.monitor.demo["until"]=0
        self.assertIsNone(self.get("/api/status").json["demo"])
        self.assertIsNotNone(self.store.events()[0]["ended"])
    def test_target_validation_remove_and_csv(self):
        self.assertEqual(self.post("/api/targets",{"name":"bad","host":"127.0.0.1; ls"}).status_code,400)
        self.assertEqual(self.post("/api/targets",{"name":"same","host":"127.0.0.1"}).status_code,400)
        r=self.post("/api/targets",{"name":"Lab PC","host":"192.168.137.1"})
        self.assertEqual(r.status_code,201)
        ident=r.json["id"]
        self.monitor.cycle()
        self.assertEqual(len(self.get("/api/status").json["targets"]),2)
        self.ping={"kind":"timeout","latency":None}
        for _ in range(3):self.monitor.cycle()
        self.assertEqual(self.client.delete("/api/targets/"+str(ident),headers=AUTH).status_code,200)
        self.assertTrue(any(x["ending_reason"]=="移除監控目標" for x in self.store.events()))
        self.assertIn(b"ending_reason",self.get("/api/export?kind=events").data)
        self.assertIn(b"at,temp,cpu",self.get("/api/export?kind=samples").data)
    def test_ai_missing_key_and_no_action(self):
        r=self.post("/api/assistant",{"question":"幫我響蜂鳴器"})
        self.assertEqual(r.json["provider"],"unavailable")
        self.assertEqual(len(self.store.events(active_only=True)),0)
    def test_ai_read_only_config(self):
        try:
            import google.genai
        except ImportError:
            self.skipTest("Gemini SDK not installed")
        ai=self.app.extensions["assistant"]
        ai.key="dummy-local-test"
        def fake_create(*,model,config):
            functions={fn.__name__:fn for fn in config.tools}
            self.assertEqual(set(functions),{"read_current_status","read_recent_alerts","read_metric_history"})
            self.assertEqual(functions["read_current_status"]()["metrics"]["temp"],44.3)
            self.assertEqual(functions["read_recent_alerts"]()["events"],[])
            return SimpleNamespace(send_message=lambda _:SimpleNamespace(text="local mock result"))
        with patch("google.genai.Client") as constructor:
            constructor.return_value.chats.create.side_effect=fake_create
            result=ai.ask("test")
        self.assertEqual(result["tools"],["read_current_status","read_recent_alerts"])
        self.assertEqual(result["provider"],"gemini")
        self.assertEqual(len(self.store.events(active_only=True)),0)
    def test_bad_json(self):
        self.assertEqual(self.post("/api/demo",{"scenario":"x"}).status_code,400)
        self.assertEqual(self.post("/api/mute",{"enabled":"yes"}).status_code,400)
        self.assertEqual(self.post("/api/assistant",{"question":""}).status_code,400)

if __name__=="__main__":unittest.main()
