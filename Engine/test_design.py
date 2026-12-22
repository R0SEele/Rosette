import io
import json
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import design
import desktop
import domains
import integrations
import team
from engine import Engine,draft
from storage import Store
from fixture import simulate
from test_engine import response


class DesignTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base=Path(temp.name)
        self.ws=self.base/"product"
        self.ws.mkdir()
        self.store=Store(self.base/"state")
        self.addCleanup(self.store.close)
        self.engine=Engine(self.base/"state",simulate,store=self.store,managed=True)
        self.addCleanup(self.engine.close)
        self.module=dict(kind="mcu",family="stm32",route="FreeRTOS",model="STM32F4")
    def wait(self):
        for _ in range(200):
            with self.engine.lock:
                if not self.engine.active:return
            time.sleep(.01)
        self.fail("worker stuck")
    def test_questions_survive_restart_and_gate_dispatch(self):
        job=self.engine.create(dict(goal="想做一台便携式采集仪",modules=[self.module]))
        self.assertTrue(self.engine.dispatch(job,"plan"))
        self.wait()
        self.engine.close()
        other=Engine(self.base/"state",simulate,store=self.store,managed=True)
        self.addCleanup(other.close)
        p=other.jobs[job]
        self.assertEqual(p["status"],"clarifying")
        self.assertFalse(other.queue())
        self.assertFalse(other.dispatch(job,"plan"))
        self.assertEqual(len(p["questions"]),2)
        answers={"0":"FreeRTOS","1":"2kHz"}
        rev=p["rev"]
        for args in [dict(rev=rev-1,notes=answers),dict(rev=rev,notes={"0":"x"}),dict(rev=rev,notes={"0":"x","1":" "})]:
            with self.assertRaises(ValueError):other.action(job,"answer",args)
        self.assertEqual(p["decisions"],[])
        with self.assertRaises(ValueError):other.action(job,"approve",dict(rev=rev))
        other.action(job,"answer",dict(rev=rev,notes=answers))
        self.assertTrue(other.dispatch(job,"plan"))
        for _ in range(100):
            with other.lock:
                if not other.active:break
            time.sleep(.02)
        self.assertEqual(p["status"],"approval")
        self.assertFalse(other.dispatch(job,"T1"))
        for node in p["nodes"]:
            prompt,schema=team.prompt(p,node)
            self.assertIn("2kHz",prompt)
            self.assertIn("FreeRTOS",prompt)
            if node["id"]=="plan":self.assertIn("questions",schema["required"])
    def test_question_limit_validation(self):
        for questions in ["question",[{}]*6,[dict(question="x",why="t",options="text")]]:
            with self.assertRaises(ValueError):design.questions(dict(questions=questions))
        self.engine.execute=lambda *args:dict(tasks=[{}],questions=[dict(question="x",why="t",options=[])])
        job=self.engine.create(dict(goal="ask"))
        self.engine.dispatch(job,"plan")
        self.wait()
        p=self.engine.jobs[job]
        for _ in range(2):
            self.assertTrue(self.engine.dispatch(job,"plan"))
            self.wait()
        self.assertEqual(p["status"],"failed")
        self.assertIn("追问",p["incidents"][0]["problem"])
    def test_matching_rules_only_no_diagnostic_leaks(self):
        p=draft(dict(goal="test",modules=[self.module,dict(kind="fpga",family="gowin")]))
        design.record(p,"firmware","T2","debug-local","do-not-send")
        q=draft(dict(goal="goal",modules=[self.module]))
        self.assertFalse(design.lessons([p],q,"lead"))
        p["incidents"][0]["rule"]="check IRQ priorities"
        self.assertFalse(design.lessons([p],q,"mechanical"))
        for role in ["lead","firmware","review"]:
            self.assertEqual(design.lessons([p],q,role),[dict(role="firmware",rule="check IRQ priorities")])
        q["modules"]=[dict(self.module,route="裸机"),dict(kind="fpga",family="gowin")]
        self.assertFalse(design.lessons([p],q,"lead"))
    def test_review_storage_disable_and_trash(self):
        def blocked(p,n,*args):
            if n["id"]=="review":
                return dict(summary="x",passed=False,pending="",issues=[dict(task="T1",reason="单位",fix="mm")])
            return response(p,n,*args)
        self.engine.execute=blocked
        job=self.engine.create(dict(goal="test"))
        p=self.engine.jobs[job]
        self.engine.dispatch(job,"plan")
        self.wait()
        self.engine.action(job,"approve",dict(rev=p["rev"]))
        for task in ["T1","T2","T3","review"]:
            self.assertTrue(self.engine.dispatch(job,task))
            self.wait()
        self.assertEqual(p["status"],"working")
        self.assertEqual(p["repair"]["owners"],["T1"])
        self.engine.action(job,"stop",{})
        self.assertEqual(p["status"],"paused")
        entry=p["incidents"][0]
        self.assertEqual((entry["role"],entry["suggestion"]),("software","mm"))
        for rule in ["always check units","","avoid unit mismatch"]:
            self.engine.action(job,"lesson",dict(task=entry["id"],rev=p["rev"],note=rule))
            self.assertEqual(bool(design.lessons(self.engine.jobs.values(),p,"lead")),bool(rule))
        self.engine.action(job,"trash",dict(rev=p["rev"]))
        self.assertFalse(design.lessons(self.engine.jobs.values(),p,"lead"))
        self.engine.action(job,"purge",dict(rev=self.engine.trash[job]["rev"],confirmed=True))
        self.assertFalse(self.store.projects())

    def test_gowin_and_unknown_tools(self):
        module=dict(kind="fpga",family="gowin",model="Tang Nano 9K",tool="GOWIN EDA")
        tools={k:dict(t,path="") for k,t in integrations.catalog.items()}
        self.assertEqual(design.tool_status([module],tools)[0]["state"],"missing")
        tools["gowin"]["path"]="dummy"
        self.assertEqual(design.tool_status([module],tools)[0]["state"],"detected")
        self.assertEqual(design.tool_status([dict(module,tool="my tool")],tools)[0]["state"],"unknown")
        self.assertFalse(domains.fits(tools["gowin"],"amd7"))
        f=self.ws/"top.gprj"
        f.write_text('<!DOCTYPE gowin-fpga-project><Project><Device name="GW1NR-9C">chip</Device><File path="src/top.v"/></Project>',encoding="utf-8")
        preview=integrations.read_file(f)
        self.assertIn("1 个文件引用",preview)
        self.assertIn("GW1NR-9C",preview)

    def test_report_and_archive_use_frozen_template(self):
        self.engine.execute=response
        job=self.engine.create(dict(goal="my goal",workspace=str(self.ws),modules=[self.module],
                                    template=design.template("report","custom {{项目目标}} · {{实现路线}}")))
        self.engine.dispatch(job,"plan")
        self.wait()
        p=self.engine.jobs[job]
        self.engine.action(job,"approve",dict(rev=p["rev"]))
        for task in ["T1","T2","T3","review"]:
            self.assertTrue(self.engine.dispatch(job,task))
            self.wait()
        report=(Path(p["delivery"])/"REPORT.md").read_text("utf8")
        self.assertIn("custom my goal",report)
        self.assertIn("FreeRTOS",report)
        self.assertIn("独立审查",report)
        with zipfile.ZipFile(io.BytesIO(self.engine.bundle(job))) as z:
            self.assertEqual(z.read("REPORT.md").decode(),report)
    def test_template_import_and_delete(self):
        with patch("desktop.runner.version",return_value="offline"),patch("desktop.it.discover",return_value={}):
            app=desktop.Desktop(self.base/"app",managed=True)
            self.addCleanup(app.store.close)
            self.addCleanup(app.engine.close)
            f=self.ws/"规格.md"
            f.write_text("## {{项目名称}}",encoding="utf-8-sig")
            r=app.request("template_read",dict(native=str(f)))
            data=app.request("template",dict(name="test",**r))
            key=next(k for k in data["templates"] if k.startswith("user-"))
            pid=app.request("create",dict(mode="auto",goal="t",workspace=str(self.ws),template=key,modules=[self.module]))["id"]
            app.request("template",dict(key=key,remove=True))
            self.assertEqual(app.engine.jobs[pid]["template"]["body"],"## {{项目名称}}")
            self.assertNotIn(key,json.loads(app.file.read_text("utf8"))["templates"])
            with self.assertRaises(ValueError):app.request("template",dict(key="delivery",remove=True))
            with self.assertRaises(ValueError):design.template("test","{{错别字}}")
            f.write_bytes(b"\x00")
            with self.assertRaises(ValueError):design.read_template(f)
