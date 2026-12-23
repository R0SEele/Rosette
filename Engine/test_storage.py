import copy
import json
import tempfile
import time
import threading
import unittest
from pathlib import Path
from storage import Store
from engine import Engine, draft
from fixture import simulate

class NativeStorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name)
        self.store=Store(self.base)
        self.engine=Engine(self.base,simulate,store=self.store,managed=True)
    def tearDown(self):
        self.engine.close()
        self.store.close()
    def reopen(self):
        self.engine.close()
        self.store.close()
        self.store=Store(self.base)
        self.engine=Engine(self.base,simulate,store=self.store,managed=True)
    def wait_done(self):
        for _ in range(250):
            with self.engine.lock:
                if not self.engine.active:return
            time.sleep(.01)
        self.fail("unfinished fixture")
    def make_ready(self,limit=2):
        key=self.engine.create(dict(goal="离线数据采集",limit=limit))
        self.assertTrue(self.engine.dispatch(key,"plan"))
        self.wait_done()
        self.assertEqual(self.engine.jobs[key]["status"],"approval")
        return key
    def trashed(self):
        key=self.make_ready()
        p=self.engine.jobs[key]
        self.engine.action(key,"trash",dict(rev=p["rev"]))
        return self.engine.trash[key]
    def test_reopening_interrupted_project_pauses_and_keeps_task(self):
        key=self.engine.create(dict(goal="interrupt"))
        self.assertEqual(self.engine.jobs[key]["nodes"][0]["attempt"],0)
        self.reopen()
        p=self.engine.jobs[key]
        self.assertEqual(p["status"],"paused")
        self.assertFalse(self.engine.dispatch(key,"plan"))
        self.engine.action(key,"resume",dict(rev=p["rev"]))
        self.assertTrue(self.engine.dispatch(key,"plan"))
        self.wait_done()
        self.assertEqual(self.engine.jobs[key]["status"],"approval")
    def test_legacy_import_is_once_even_after_purge(self):
        p=draft(dict(goal="一次性迁移"))
        folder=self.base/p["id"]
        folder.mkdir()
        p["status"]="paused"
        p["trashed"]=1
        path=folder/"project.json"
        path.write_text(json.dumps(p),"utf8")
        self.reopen()
        self.assertEqual(len(self.store.projects()),1)
        self.engine.purge([p])
        self.reopen()
        self.assertEqual(self.store.projects(),[])
        self.assertTrue(path.is_file())
    def test_snapshots_and_undo_survive_restart_then_cascade(self):
        key=self.make_ready()
        orig=self.engine.jobs[key]
        self.engine.action(key,"remove_task",dict(rev=orig["rev"],task="T2",affected=["T2","T4"]))
        self.reopen()
        item=self.engine.jobs[key]
        self.assertEqual(len(item["nodes"]),4)
        self.engine.action(key,"undo_remove",dict(rev=item["rev"]))
        restored=self.engine.jobs[key]
        self.assertEqual(restored["nodes"],orig["nodes"])
        self.engine.action(key,"trash",dict(rev=restored["rev"]))
        item=self.engine.trash[key]
        self.engine.action(key,"purge",dict(rev=item["rev"],confirmed=True))
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM snapshots").fetchone()[0],0)
        self.assertEqual(self.store.projects(),[])
    def test_atomic_bulk_delete_rejects_changed_last_record(self):
        a,b=self.trashed(),self.trashed()
        bad=copy.deepcopy(b)
        bad["title"]="changed"
        with self.assertRaises(ValueError):self.store.purge({a["id"]:a,b["id"]:bad})
        self.assertEqual(len(self.store.projects()),2)
        self.assertEqual(self.engine.purge([a,b],True),2)
        self.reopen()
        self.assertEqual(self.store.projects(),[])
    def test_preapproval_and_stale_dispatch_fail_closed(self):
        key=self.make_ready()
        self.assertFalse(self.engine.dispatch(key,"T1"))
        p=self.engine.jobs[key]
        self.engine.action(key,"approve",dict(rev=p["rev"]))
        self.assertFalse(self.engine.dispatch(key,"T2"))
        self.assertFalse(self.engine.dispatch(key,"review"))
        self.engine.action(key,"stop",{})
        self.assertFalse(self.engine.dispatch(key,"T1"))
        self.assertEqual(p["status"],"paused")
    def test_parallel_limits_and_duplicate_dispatch(self):
        # With spare host capacity the default global limit is three.
        self.engine.max_parallel=4
        self.check_parallel_dispatch([True,True,False],3)
    def test_parallel_limits_on_small_host(self):
        self.engine.max_parallel=2
        self.check_parallel_dispatch([True,False,False],2)
    def check_parallel_dispatch(self,expected,slots):
        events=threading.Event()
        def blocked(*args):
            events.wait(3)
            return simulate(*args)
        key=self.make_ready(1)
        p=self.engine.jobs[key]
        self.engine.action(key,"approve",dict(rev=p["rev"]))
        self.assertTrue(self.engine.dispatch(key,"T1"))
        self.wait_done()
        self.engine.execute=blocked
        try:
            self.assertTrue(self.engine.dispatch(key,"T2"))
            self.assertFalse(self.engine.dispatch(key,"T2"))
            self.assertFalse(self.engine.dispatch(key,"T3"))
            keys=[self.engine.create(dict(goal="more")) for i in range(3)]
            self.assertEqual([self.engine.dispatch(k,"plan") for k in keys],expected)
            self.assertEqual(len(self.engine.active),slots)
        finally:events.set()
        self.wait_done()
        self.assertFalse(self.engine.dispatch(key,"T2"))
        self.assertTrue(self.engine.dispatch(key,"T3"))
        self.wait_done()
        self.assertTrue(self.engine.dispatch(key,"T4"))
        self.wait_done()
        self.assertTrue(self.engine.dispatch(key,"review"))
        self.wait_done()
        self.assertEqual(p["status"],"ready")
        self.assertEqual(sum(n["attempt"] for n in p["nodes"]),6)
