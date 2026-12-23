import copy, json, tempfile, unittest, zipfile
from pathlib import Path
from unittest.mock import patch
import desktop, engine, history, project_ops as ops, quality, shared, storage
from test_release import project

class History(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder=Path(temp.name).resolve(strict=True)
        self.ws=self.folder/"中文 work"
        self.ws.mkdir()
        self.store=storage.Store(self.folder/"data")
        self.addCleanup(self.store.close)
        self.e=engine.Engine(self.folder/"data",store=self.store,managed=True)
        self.addCleanup(self.e.close)
        p=project()
        p["workspace"]=str(self.ws)
        self.e.jobs[p["id"]]=p
        self.pid=p["id"]
        self.e.save(p)
    def op(self,name,**kwargs):
        return history.request(self.e,name,dict(id=self.pid,rev=self.e.jobs[self.pid]["rev"],confirmed=True,**kwargs))
    def test_import_existing(self):
        root=self.folder/"original"
        root.mkdir()
        (root/"main.py").write_text("if (\n")
        (root/"data.csv").write_text("VCC,3.3")
        (root/".env").write_text("not for export")
        (root/"credentials.json").write_text("{}")
        (root/"config.py").write_text("password = 'exampleonly'")
        (root/"another.bin").write_bytes(b"firmware")
        (root/".git").mkdir()
        (root/".git/HEAD").write_text("a"*40)
        info=ops.index(str(root))
        self.assertEqual(set(info["bodies"]),{"main.py","data.csv"})
        self.assertEqual(info["git"],"a"*40)
        pkg=ops.intake(info,["main.py","data.csv"],"修复故障")
        self.assertEqual(len(pkg["_intake"]["overview"]["baseline"]),1)
        pid=self.e.adopt(pkg,dict(goal="导入",workspace=str(self.ws)))
        p=self.e.jobs[pid]
        self.assertEqual(p["status"],"approval")
        self.assertFalse(self.e.active)
        self.assertFalse(p["permissions"])
        self.assertEqual((root/"main.py").read_text(),"if (\n")
    def test_import_with_unchanged_paths_and_no_execution(self):
        root=self.folder/"original.zip"
        with zipfile.ZipFile(root,"w") as z:z.writestr("src/run.py","raise RuntimeError('should not run')")
        info=ops.index(str(root))
        pkg=ops.intake(info,["src/run.py"],"核对")
        pid=self.e.adopt(pkg,dict(goal="接手",workspace=str(self.ws)))
        p=self.e.jobs[pid]
        shared.snapshot(p)
        self.assertTrue((Path(p["shared"]["path"])/"src/run.py").is_file())
        self.assertFalse(self.e.dispatch(pid,"T1"))
        for path in ("../no","a\\foo","C:/data.json"):
            with zipfile.ZipFile(root,"w") as z:z.writestr(path,"dummy")
            with self.assertRaises(ValueError):ops.index(str(root))
    def test_restore_and_diff(self):
        p=self.e.jobs[self.pid]
        baseline=quality.files_of(p)
        self.op("milestone",label="硬件接口基线")
        note=dict(path="hardware/table.csv",content="SAMPLE,100,us",base=shared.digest(baseline["hardware/table.csv"]))
        self.op("patch",edits=[note])
        self.assertEqual(self.e.jobs[self.pid]["nodes"][2]["state"],"pending")
        D=self.op("diff",revision=0,path=note["path"])
        self.assertIn("SAMPLE,100,us",D["diff"])
        self.assertEqual(D["items"][0]["category"],"interface")
        with self.assertRaises(ValueError):self.op("patch",edits=[note])
        self.op("restore_revision",revision=0)
        self.assertEqual(quality.files_of(self.e.jobs[self.pid]),baseline)
        self.assertGreater(len(self.op("history")["items"]),1)
    def test_append_edges_and_retained_work(self):
        self.op("add_task",role="qa",title="测试",check="测试",paths=["qa/a.py"],brief="复验",depends=["T2"])
        p=self.e.jobs[self.pid]
        self.assertEqual(p["nodes"][-2]["id"],"T3")
        self.assertEqual(p["nodes"][1]["state"],"done")
        self.assertEqual(p["nodes"][-1]["depends"],["T3"])
        self.op("dependencies",edges={"T3":["T1"]})
        with self.assertRaises(ValueError):self.op("dependencies",edges={"T2":[]})
        self.assertFalse(self.e.active)
    def test_criteria_change_requires_reason(self):
        p=self.e.jobs[self.pid]
        d={k:p[k] for k in ("requirements","cases","interfaces")}
        with self.assertRaises(ValueError):self.op("criteria",reason="",**d)
        self.op("criteria",reason="调整测试",**d)
        self.assertEqual(self.e.jobs[self.pid]["status"],"approval")
    def test_semantic_diff(self):
        self.assertEqual(ops.change_type("app.py","x = 1","x=1 # hello",{}),"comment")
        self.assertEqual(ops.change_type("app.py","x = 1","x = 2",{}),"implementation")
