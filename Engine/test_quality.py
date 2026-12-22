"""Delivery gate, local consultation and read-only archive tests."""
import io, json, tempfile, unittest, zipfile
from pathlib import Path
from unittest.mock import patch
import desktop, engine, quality, team, integrations

class Quality(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base=Path(temp.name)
        self.ws=self.base/"workspace"
        self.ws.mkdir()
        with patch("desktop.it.discover",return_value={}),patch("desktop.runner.version",return_value="offline"):
            self.app=desktop.Desktop(self.base/"app",managed=True,demo=True)
        self.addCleanup(self.app.store.close)
        self.addCleanup(self.app.engine.close)
        self.e=self.app.engine
        self.p=p=engine.draft(dict(goal="测试高云工程",workspace=str(self.ws),platform="gowin",documents={}))
        self.pid=p["id"]
        self.e.jobs[p["id"]]=p
        p.update(status="ready",contract="仅提供文本",acceptance="仅审查代码")
        p["nodes"][0]["state"]="done"
        files={"fpga/core.v":"module core; endmodule","fpga/pins.cst":'IO_LOC "clk" A1;',
               "fpga/top.sdc":"create_clock -period 20 [get_ports {clk}]",
               "fpga/design.gprj":'<Project><Device>GWTEST123-4</Device><FileList><File path="core.v"/><File path="pins.cst"/><File path="top.sdc"/></FileList></Project>'}
        work=team.node("T1","fpga","设计","设计","核验",list(files),["plan"],"done")
        work["result"]=dict(files=[dict(path=k,content=v) for k,v in files.items()],risks="",summary="done",verification="static")
        review=team.node("review","review","审查","审查","审查",[],["T1"],"done")
        review["result"]=dict(issues=[],passed=True,pending="",summary="仅静态检查")
        p["nodes"]+=[work,review]
        self.e.save(p)

    def action(self,op,**args):
        return self.e.action(self.pid,op,dict(rev=self.p["rev"],**args))

    def test_gate_and_scope(self):
        self.assertEqual(quality.target(self.p),"flash")
        self.assertEqual(len(quality.inspect(self.p)["missing"]),2)
        with self.assertRaisesRegex(ValueError,"交付未达标"):self.action("accept")
        self.p["target"]="native"
        self.assertTrue(quality.inspect(self.p)["can_accept"])
        self.p["nodes"][1]["result"]["files"][2]["content"]="# create_clock -period 20"
        with self.assertRaises(ValueError):self.action("accept")
        self.p["target"]="source"
        self.action("accept")
        self.assertEqual(self.p["status"],"done")

    def test_gowin_and_fsharp_are_distinct(self):
        self.assertEqual(team.safe_path("src/core.fs"),"src/core.fs")
        self.assertEqual(quality.target(dict(platform="stm32",secondary=["gowin"])),"flash")
        with self.assertRaises(ValueError):quality.target(dict(platform="other",target="flash"))
        spec=team.prompt(self.p,self.p["nodes"][0])[0]
        self.assertIn("禁止擅自降低",spec)
        self.assertIn("高云工程与 .fs 位流",spec)

    def test_review_override_and_revision(self):
        r=self.p["nodes"][-1]["result"]
        r.update(passed=False,issues=[dict(task="T1",reason="时钟不匹配",fix="补充时钟")])
        self.p.update(target="source",status="changes")
        self.assertFalse(quality.inspect(self.p)["can_accept"])
        self.action("revise",task="T1",note="重新检查")
        self.assertIn("时钟不匹配",team.prompt(self.p,self.p["nodes"][1])[0])
        self.assertEqual(quality.inspect(self.p)["issues"],[])
        self.assertEqual(self.p["nodes"][-1]["state"],"pending")

    def test_manual_build_rechecked(self):
        fs=self.ws/"sample.fs";fs.write_bytes(b"01"*1024+b"\n")
        timing=self.ws/"timing.rpt";timing.write_text("slack summary",encoding="utf8")
        params=dict(bitstream=str(fs),timing=str(timing),confirmed=True)
        with self.assertRaises(ValueError):self.action("attach_build",**dict(params,confirmed=False))
        timing.write_text("Slack (VIOLATED) -1.2",encoding="utf8")
        with self.assertRaisesRegex(ValueError,"时序违例"):self.action("attach_build",**params)
        timing.write_text("slack summary",encoding="utf8")
        self.action("attach_build",**params)
        self.assertTrue((Path(self.p["delivery"])/"build/sample.fs").is_file())
        with zipfile.ZipFile(io.BytesIO(self.e.bundle(self.pid))) as z:
            self.assertEqual(z.read("build/sample.fs"),fs.read_bytes())
            self.assertNotIn(str(self.ws),z.read(".rosette-report.json").decode())
        fs.write_bytes(b"replaced")
        with self.assertRaisesRegex(ValueError,"重新关联"):self.action("accept")
        with self.assertRaises(ValueError):self.e.bundle(self.pid)
        self.action("replan",note="补足板级")
        self.assertNotIn("build",self.p)
        self.assertEqual(self.p["status"],"planning")

    def test_consultation_is_separate(self):
        d=dict(id=self.pid,rev=0,role="fpga",question="哪里需要修改？")
        with self.assertRaises(ValueError):self.app.request("consult",dict(d,role="backend"))
        with self.assertRaises(ValueError):self.app.request("consult",dict(d,rev=5))
        self.app.request("consult",d)
        self.assertEqual(self.p["rev"],0)
        self.assertEqual(len(self.app.store.conversation(self.pid)),1)
        self.action("trash")
        self.e.purge([dict(id=self.pid,rev=self.e.trash[self.pid]["rev"])])
        self.assertEqual(self.app.store.conversation(self.pid),[])

    def test_external_legacy(self):
        meta=integrations.manifest(self.p)
        meta.pop("target")
        meta["modules"]=[dict(files=["fpga/core.v"],role="fpga")]
        meta["review"].update(passed=False,issues=[dict(task="T1",reason="复位错误",fix="同步复位")])
        path=self.ws/"old.zip"
        with zipfile.ZipFile(path,"w") as z:
            z.writestr("Deliveries/abc/1/.rosette-report.json",json.dumps(meta))
            z.writestr("Deliveries/abc/1/fpga/core.v","module core; endmodule")
            z.writestr("Deliveries/abc/1/README.md","# 旧版")
        pkg=self.app.request("inspect_zip",dict(native=str(path)))
        self.assertIn("1 项问题",pkg["quality"]["summary"])
        self.assertIn("缺少 .fs",pkg["quality"]["summary"])
        self.assertEqual(pkg["nodes"][0]["id"],"T1")
        self.assertEqual(self.app.request("zip_file",dict(id=pkg["id"],name="README.md"))["body"],"# 旧版")
        d=dict(id=pkg["id"],role="fpga",question="复位问题？")
        self.app.request("consult",d)
        body,_=quality.consultation(self.app.package,"fpga","复位问题？",[])
        self.assertIn("同步复位",body)
        self.assertIn("module core",body)
        self.assertFalse((self.ws/"Deliveries").exists())
        self.assertEqual(list(self.e.jobs),[self.pid])

    def test_bad_package(self):
        for k in ["../outside.v","x/.rosette-report.json","c:/bad.v","A.V"]:
            path=self.ws/"bad.zip"
            with zipfile.ZipFile(path,"w") as z:
                z.writestr(".rosette-report.json",json.dumps(integrations.manifest(self.p)))
                z.writestr("a.v","contents")
                z.writestr(k,"contents")
            with self.assertRaises(ValueError):quality.archive(path)
