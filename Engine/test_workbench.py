"""Offline product-tool contracts. No vendor installation or physical device required."""
import json, tempfile, threading, unittest, zipfile
from pathlib import Path
from unittest.mock import patch
import adapters, desktop, engine, integrations as it, probes, quality, shared, team, verification, workbench
import tool_profiles as profiles
from test_repair import ok

class Workbench(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name).resolve()
        self.root=self.base/"产品 A"
        self.root.mkdir()
        self.token=threading.Event()
        self.path="mechanical/底座.plate.json"
        self.p=self.project("acad",{self.path:profiles.PLATE})

    def project(self,key,files):
        p=engine.draft(dict(goal="多软件测试",workspace=str(self.root),documents={}))
        role=next(iter(files)).split("/")[0]
        n=team.node("T1",role,"设计","实现","检查",list(files),["plan"])
        n.update(result=dict(summary="测试",risks="",verification="待测",files=[dict(path=k,content=v) for k,v in files.items()]))
        review=team.node("review","review","复核","","",[],["T1"])
        review.update(result=ok())
        p["nodes"].extend([n,review])
        p.update(required_checks=probes.policy(p,{key:True}),status="ready")
        return p

    def verify(self,p=None,tools=None):
        p=p or self.p
        proof=verification.static(p)
        workbench.verify(p,tools if tools is not None else profiles.endpoints(it.catalog),self.token,lambda msg:None,proof)
        p["validation"]=proof
        return proof

    def test_profiles_cover_catalog_and_outputs(self):
        self.assertEqual(set(it.catalog),set(profiles.EXISTING)|(set(profiles.RECIPES)-profiles.EXTRA.keys()))
        self.assertEqual(set(profiles.RECIPES),set(workbench.OUTPUTS))
        for key,r in profiles.RECIPES.items():
            self.assertTrue(profiles.applicable(key,"FILE"+r["suffixes"][0].upper()))
            self.assertIn(key,probes.LABELS)
            self.assertEqual(r["mode"],"后台执行" if r["helper"] else "文件处理")

    def test_dependency_discovery_is_not_gui_detection(self):
        exe=self.root/"BIN/PDS.EXE"
        exe.parent.mkdir()
        exe.touch()
        tools={"proteus":dict(path=str(exe))}
        self.assertEqual(profiles.endpoints(tools),{})
        (exe.parent/"SDFGEN.EXE").touch()
        self.assertEqual(Path(profiles.endpoints(tools)["proteus"]).name.lower(),"sdfgen.exe")
        uv=self.root/"uv4.exe";uv.touch()
        tools["keil"]=dict(path=str(uv))
        self.assertNotIn("keil",profiles.endpoints(tools))
        self.assertFalse(profiles.resolve("keil",{"keil":dict(path=str(exe))}))

    def test_component_override_is_specific_to_vendor_tool(self):
        gui=self.root/"PDS.EXE"
        gui.touch()
        exe=self.root/"Helpers"/"SDFGEN.EXE"
        exe.parent.mkdir();exe.touch()
        tools={"proteus":dict(path=str(gui),helper_path=str(exe))}
        self.assertEqual(profiles.resolve("proteus",tools),str(exe))
        tools["proteus"]["helper_path"]=str(gui)
        self.assertFalse(profiles.resolve("proteus",tools))
        exe.unlink()
        tools["proteus"]["helper_path"]=str(exe)
        self.assertFalse(profiles.resolve("proteus",tools))

    def test_authorization_checks_exact_files_and_subset(self):
        p=self.project("acad",{self.path:profiles.PLATE,"mechanical/b.plate.json":"{}"})
        for val in (False,"true",[],["unknown.plate.json"],[self.path,self.path],["../a"]):
            with self.assertRaises(ValueError):probes.policy(p,{"acad":val})
        p["required_checks"]=probes.policy(p,{"acad":[self.path]})
        self.assertTrue(self.verify(p)["evidence"]["acad"]["passed"])
        self.assertIn("Engineering/acad/01/outline.dxf",quality.artifact_files(p))
        p["required_checks"]["acad"].append("mechanical/b.plate.json")
        self.assertFalse(quality.inspect(p)["can_accept"])
        with self.assertRaises(ValueError):quality.artifact_files(p)

    def test_agent_cannot_run_unselected_tools_or_other_files(self):
        task=self.p["nodes"][1]
        shared.snapshot(self.p)
        desk=shared.Copy(self.p,task,self.root,lambda _:None,lambda _:None,self.token,{"acad":"internal"})
        with self.assertRaises(ValueError):desk.check("engineering")
        desk.call("rosette_write",dict(path=self.path,offset=0,remove=0,content=profiles.PLATE))
        self.assertIn("4 孔",desk.check("engineering")["checks"][-1])
        self.p["required_checks"].clear()
        with self.assertRaises(ValueError):desk.check("engineering")
        self.assertFalse((self.root/"ToolRuns/sw").exists())

    def test_tampered_result_and_zip_cannot_pass(self):
        self.assertFalse(quality.inspect(self.p)["can_accept"])
        self.verify()
        self.assertTrue(quality.inspect(self.p)["can_accept"])
        dest=Path(it.publish(self.p))
        self.assertTrue((dest/"Engineering/acad/01/outline.dxf").is_file())
        app=engine.Engine(self.base/"db")
        self.addCleanup(app.close)
        app.jobs[self.p["id"]]=self.p
        good=self.root/"good.zip"
        good.write_bytes(app.bundle(self.p["id"]))
        self.assertTrue(quality.archive(good)["quality"]["checks"][-1]["ok"])
        bad=self.root/"bad.zip"
        with zipfile.ZipFile(good) as source,zipfile.ZipFile(bad,"w") as out:
            for name in source.namelist():
                if not name.endswith(".dxf"):out.writestr(name,source.read(name))
        self.assertFalse(quality.archive(bad)["quality"]["checks"][-1]["ok"])
        r=self.p["validation"]["evidence"]["acad"]["results"][0]
        (self.root/r["folder"]/"outline.dxf").write_bytes(b"new")
        with self.assertRaises(ValueError):app.action(self.p["id"],"accept",dict(rev=self.p["rev"]))
        self.assertEqual(self.p["hold"]["kind"],"tool")
        with self.assertRaises(ValueError):app.bundle(self.p["id"])

    def test_failure_reopens_owner_even_when_review_passes(self):
        self.p["nodes"][1]["result"]["files"][0]["content"]=profiles.PLATE.replace("3.2","30")
        app=engine.Engine(self.base/"db",lambda *args:ok(),managed=True)
        self.addCleanup(app.close)
        app.tool_provider=lambda:{"acad":"internal"}
        node=self.p["nodes"][-1]
        result=app.integrate(self.p,node,lambda _:None,self.token)
        self.assertFalse(result[0]["passed"])
        self.assertEqual(result[0]["issues"][0]["task"],"T1")
        app.save(self.p)
        app.finish_review(self.p,node,result)
        self.assertEqual(self.p["status"],"working")
        self.assertIn("孔位",self.p["nodes"][1]["review_notes"][0]["reason"])

    def test_missing_program_blocks_and_cancel_stops(self):
        p=self.project("keil",{"firmware/a.mdk.json":profiles.RECIPES["keil"]["sample"]})
        result=self.verify(p,{})
        self.assertIn("Keil",result["blocked"])
        self.assertFalse(result["issues"])
        self.assertFalse(quality.inspect(p)["can_accept"])
        self.token.set()
        with self.assertRaises(ValueError):self.verify()

    def test_firmware_integrity_and_c_restrictions(self):
        self.assertEqual(adapters.hex_size(b":0100000001FE\n:00000001FF\n"),1)
        for raw in (b":00000001FF",b":0100000001FF\n:00000001FF",b"demo"):
            with self.assertRaises(ValueError):adapters.hex_size(raw)
        for item in ('#include "C:/file.h"','asm("x")','__attribute__((used))','%:pragma','\\\n'):
            with self.assertRaises(ValueError):adapters.isolated_source(item)

    def test_closed_inputs_for_cad_rtl_and_netlists(self):
        for key,body in (("td",profiles.RTL.replace("EG4S20BG256","x;exit")),("td",profiles.RTL.replace("assign","$readmemh")),
                         ("bambu",profiles.TETRA+"\nmtllib x"),("ad",profiles.NET.replace("R2.1","R1.1")),
                         ("keil",profiles.RECIPES["keil"]["sample"].replace("app_init","other")),
                         ("spice",profiles.CIR.replace(".end",".include other\n.end"))):
            with patch("adapters.execute") as fn,self.assertRaises(ValueError):
                adapters.perform(key,("uv","mx") if key=="keil" else "invalid",self.root,"file",body,{},self.token)
            fn.assert_not_called()

    def test_document_parsers_do_not_execute(self):
        files={"software/m.py":"raise RuntimeError('not evaluated')","software/w.workspace.txt":"software/m.py"}
        for key in ("py","vscode"):
            result=self.verify(self.project(key,files))
            self.assertTrue(result["evidence"][key]["passed"])
        files={"firmware/a.ewp":"<project><configuration><name>Debug</name></configuration><file><name>$PROJ_DIR$/a.c</name></file></project>","firmware/a.c":"int x;"}
        self.assertTrue(self.verify(self.project("iar",files))["evidence"]["iar"]["passed"])
        del files["firmware/a.c"]
        self.assertTrue(self.verify(self.project("iar",files))["issues"])

    def test_offline_files_and_mesh(self):
        for key in ("py","esim","edraw","ult","acad","ad"):
            r=profiles.RECIPES[key]
            p=self.project(key,{"software/sample"+r["suffixes"][0]:r["sample"]})
            self.assertTrue(self.verify(p)["evidence"][key]["passed"])
            self.assertEqual(len(quality.artifact_files(p)),len(workbench.names(key)))
        for example in ("I00.0,Test","I0.0,Test","Q0.1,Run","Q0.1,=cmd"):
            p=self.project("esim",{"software/sample.plc.csv":profiles.RECIPES["esim"]["sample"]+"\n"+example})
            self.assertTrue(self.verify(p)["issues"])

    def test_desktop_manual_file_and_image_are_scoped(self):
        with patch("desktop.runner.version",return_value="test"),patch("desktop.it.discover",return_value={k:dict(t,path="") for k,t in it.catalog.items()}):
            app=desktop.Desktop(self.base/"data")
        self.addCleanup(app.engine.close)
        path=self.root/"input.plate.json";path.write_text(profiles.PLATE)
        args=dict(key="acad",root=str(self.root),native=str(path))
        self.assertTrue(app.request("software_sample",args)["ok"])
        self.assertTrue(app.request("software_file",args)["ok"])
        self.assertEqual(app.info()["samples"]["acad"]["kind"],"文件")
        with self.assertRaises(ValueError):app.request("software_file",dict(args,native=str(self.base/"a.plate.json")))
        f=self.root/"test.img";f.write_bytes(b"test")
        for data in (b"test",b"changed"):
            result=app.request("check_image",dict(root=str(self.root),native=str(f),sha=workbench.sha(data)))
            self.assertEqual(result["ok"],data==b"test")

    def test_moba_requires_registered_device_and_interactive_choice(self):
        with patch("desktop.runner.version",return_value="test"),patch("desktop.it.discover",return_value={"moba":dict(path=str(self.base/"MobaXterm.exe"))}):
            app=desktop.Desktop(self.base/"data")
        self.addCleanup(app.engine.close)
        (self.base/"MobaXterm.exe").touch()
        record=dict(id="board1",kind="ssh",name="dev",user="robot",host="board.local",port=22)
        app.config["devices"][str(self.root)]=[record]
        args=dict(root=str(self.root),connect="board1",terminal=True,moba=True)
        with patch("desktop.subprocess.Popen") as pop:
            for change in ({"terminal":False},{"connect":"other"}):
                with self.assertRaises(ValueError):app.request("devices",dict(args,**change))
            pop.assert_not_called()
            app.request("devices",args)
            self.assertEqual(pop.call_args.args[0][1],"-newtab")
            record["host"]="other -command"
            with self.assertRaises(ValueError):app.request("devices",args)
            self.assertEqual(pop.call_count,1)
