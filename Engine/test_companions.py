"""Regression coverage for desktop integration, no live turns or native launches."""
import base64
import copy
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from desktop import Desktop
from engine import draft,Engine
from fixture import simulate
import integrations as it
import design,team,runner
from storage import Store

PNG="iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="

class DesktopFeatures(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base=Path(temp.name)

    def make(self,rel):
        p=self.base/rel
        p.parent.mkdir(parents=True,exist_ok=True)
        p.touch()
        return p

    def test_manual_path_scan_registry_and_environment(self):
        reg=self.make("Vendor/App/UV4/UV4.exe")
        explicit=self.make("Alternate/Keil5.exe")
        user=self.make("tools/我的开发工具/2027/keil 5/arm/UV4/UV4.exe")
        app=self.make("install/CubeMX/STM32CubeMX.exe")
        td=self.make("other/bin/td.exe")
        with patch("integrations.installation_bases",return_value=[]),patch("integrations.registered_paths",return_value=[reg.parents[1],app]),patch.dict(os.environ,PATH=str(td.parent)):
            def scan(roots):
                return it.discover({"keil":{"path":str(explicit)}},roots)
            self.assertEqual(scan([self.base/"tools"])["keil"]["path"],str(explicit))
            explicit.unlink()
            tools=scan([self.base/"tools"])
            self.assertTrue(tools["keil"]["stale"])
            self.assertEqual(tools["keil"]["path"],str(user))
            self.assertEqual(tools["mx"]["path"],str(app))
            self.assertEqual(tools["td"]["path"],str(td))
            tools=scan([])
            self.assertEqual(tools["keil"]["path"],str(reg))
            for family,name in [("stm32","Keil5"),("stm32","CubeMX"),("anlogic","TD")]:
                result=design.tool_status([dict(family=family,model="",tool=name)],tools)
                self.assertEqual(result[0]["state"],"detected")

    def test_scan_locations_saved_and_scoped(self):
        folder=self.make("separate/prefix/IDE/bin/gw_ide.exe").parents[2]
        with patch("desktop.runner.version",return_value="test"):
            data=self.base/"data"
            first=Desktop(data,managed=True)
            self.addCleanup(first.store.close)
            self.addCleanup(first.engine.close)
            for roots in [[folder.anchor],["relative"],[str(folder)]*9]:
                with self.assertRaises(ValueError):first.request("tools",dict(scan_roots=roots))
            first.request("tools",dict(scan_roots=[str(folder)]))
            second=Desktop(data,managed=True)
            self.addCleanup(second.store.close)
            self.addCleanup(second.engine.close)
            self.assertEqual(second.info()["scan_roots"],[str(folder)])
            self.assertEqual(second.tools["gowin"]["source"],"自选目录")
            self.assertEqual(second.request("tools",dict(scan_roots=[]))["scan_roots"],[])
            self.assertTrue(folder.is_dir())

    def test_bad_attachments_are_atomic(self):
        p=draft(dict(goal="demo"))
        p.update(status="clarifying",questions=[dict(question="test")])
        old=copy.deepcopy(p)
        for images in [None,{"0":PNG},{"2":[PNG]},{"0":["bad"]},{"0":[PNG]*4},{"0":[PNG[:-8]+"dGVzdA=="]}]:
            with self.assertRaises(ValueError):design.answer(p,dict(rev=0,notes={"0":""},images=images))
            self.assertEqual(p,old)

    def test_images_survive_restart_are_private_and_purged(self):
        store=Store(self.base)
        self.addCleanup(store.close)
        def start():
            engine=Engine(self.base,simulate,store=store,managed=True)
            self.addCleanup(engine.close)
            return engine
        e=start()
        pid=e.create(dict(goal="想做一台机器人"))
        p=e.jobs[pid]
        p.update(status="clarifying",questions=[dict(question="one"),dict(question="two")])
        data=dict(rev=p["rev"],notes={"0":"一","1":""},images={"1":[PNG,PNG],"0":[PNG]})
        with patch.object(store,"save",side_effect=OSError()),self.assertRaises(OSError):
            e.action(pid,"answer",data)
        self.assertEqual(p["status"],"clarifying")
        e.action(pid,"answer",data)
        self.assertEqual([q["images"] for q in p["decisions"]],[[1],[2,3]])
        self.assertNotIn(PNG,str(e.view(pid)))
        e.close()
        other=start()
        job=other.jobs[pid]
        self.assertEqual(job["status"],"paused")
        other.action(pid,"resume",dict(rev=job["rev"]))
        actual=[]
        def capture(p,n,*args):
            actual.extend(p.get("_images",[]))
            self.assertNotIn(PNG,team.prompt(p,n)[0])
            return simulate(p,n,*args)
        other.execute=capture
        self.assertTrue(other.dispatch(pid,"plan"))
        for _ in range(250):
            with other.lock:
                if not other.active:break
            time.sleep(.01)
        self.assertEqual(job["status"],"approval",job["events"])
        self.assertEqual(actual,[base64.b64decode(PNG)]*3)
        other.action(pid,"trash",dict(rev=job["rev"]))
        other.action(pid,"purge",dict(confirmed=True,rev=other.trash[pid]["rev"]))
        self.assertEqual(store.db.execute("select count(*) from question_images").fetchone()[0],0)

    def test_full_team_handoffs_remove_restore_and_review(self):
        def answer(p,n,*args):
            if n["id"]!="plan":return simulate(p,n,*args)
            return dict(contract="项目",acceptance="交付",tasks=[
                dict(id=f"T{i}",role=role,title=role,brief="任务",check="验收",depends=["T10"] if i==11 else [],paths=[role+".md"])
                for i,role in enumerate(team.WORKERS,1)])
        engine=Engine(self.base,answer)
        self.addCleanup(engine.close)
        key=engine.create(dict(goal="full team",mode="manual",roles=team.WORKERS,limit=3))
        def wait(status):
            for _ in range(400):
                with engine.lock:
                    self.assertLessEqual(len(engine.active),3)
                    p=engine.jobs[key]
                    if p["status"]==status:return p
                time.sleep(.01)
            self.fail(p["events"])
        p=wait("approval")
        self.assertEqual(len(p["nodes"]),13)
        self.assertIn("T11",p["nodes"][-1]["depends"])
        engine.action(key,"remove_task",dict(rev=p["rev"],task="T10",affected=["T10","T11"]))
        p=wait("approval")
        self.assertEqual(len(p["nodes"]),11)
        engine.action(key,"undo_remove",dict(rev=p["rev"]))
        p=wait("approval")
        engine.action(key,"approve",dict(rev=p["rev"]))
        p=wait("ready")
        self.assertEqual(len(p["nodes"]),13)
        self.assertTrue(all(n["attempt"]==1 and n["state"]=="done" for n in p["nodes"]))
        self.assertIn("T11",team.prompt(p,p["nodes"][-1])[0])
        with self.assertRaises(ValueError):draft(dict(goal="duplicate",mode="manual",roles=["qa","qa"]))

    def test_invalid_efforts(self):
        for value in ["HIGH","high;","max more",None,True,{}]:
            with self.assertRaises(ValueError):draft(dict(goal="test",effort=value))
            with self.assertRaises(ValueError):draft(dict(goal="test",role_efforts=dict(lead=value)))
        with self.assertRaises(ValueError):draft(dict(goal="test",role_efforts=dict(unknown="low")))
        with self.assertRaises(ValueError):draft(dict(goal="test",effort="default"))
        self.assertEqual(runner.task_effort({"effort":"high","role_efforts":{"lead":"default"}},{"role":"lead"}),"")
        info=runner.capabilities(dict(inputModalities=["text"],supportedReasoningEfforts=[
                dict(reasoningEffort="high"),dict(reasoningEffort="hidden")]))
        self.assertFalse(info["images"])
        self.assertEqual(info["efforts"],["high"])
