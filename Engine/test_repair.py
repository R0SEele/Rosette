"""Whole-project repair, independent evidence, cancellation, import and release gates."""
import tempfile, threading, time, unittest
from pathlib import Path
from unittest.mock import patch
import engine, quality, repair, team, verification

def ok(**more):
    return dict(summary="已复核",passed=True,issues=[],pending="",**more)

def reject(*keys,**more):
    return dict(summary="待修复",passed=False,issues=[dict(task=k,reason="缺少入口 "+k,fix="集成 "+k) for k in keys],pending="",**more)

def graph():
    return dict(contract="接口",acceptance="可执行",tasks=[
        dict(id=f"T{i}",role="software",title="实现",brief="集成",check="核对",depends=deps,
             paths=[f"software/a{i}.py"]) for i,deps in enumerate([[],[],["T1","T2"],["T3"],[]],1)])

class Repair(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.ws=self.root/"project";self.ws.mkdir()
        self.db=self.root/"db"
        self.calls=[]
        self.review=lambda p,n:ok()
        self.worker=lambda p,n:"pass"
        self.lead=lambda p,n:dict(instructions=[dict(task="T1",fix="更换实现方式")])
        def model(p,n,notify,token):
            self.calls.append((n["id"],n["attempt"] if "attempt" in n else 0))
            team.prompt(p,n)
            if n["id"]=="plan":return graph()
            if n["id"]=="coordinate":return self.lead(p,n)
            if n["id"]=="review":return self.review(p,n)
            return dict(summary="ok",verification="static",risks="",files=[dict(path=k,content=self.worker(p,n)) for k in n["paths"]])
        self.model=model
        self.e=engine.Engine(self.db,model)
        self.addCleanup(self.e.close)
        self.pid=self.e.create(dict(goal="测试自动修复",workspace=str(self.ws),documents={}))
        self.p=self.wait("approval")
    def wait(self,status):
        for _ in range(500):
            with self.e.lock:
                p=self.e.jobs[self.pid]
                if p["status"]==status:return p
            time.sleep(.012)
        self.fail(p["events"][:5])
    def act(self,op,**kwargs):
        self.e.action(self.pid,op,dict(rev=self.p["rev"],**kwargs))
    def test_two_owners_diamond_and_no_failed_publication(self):
        self.review=lambda p,n:reject("T1","T2","T1") if n["attempt"]==1 else ok()
        def implement(p,n):
            if n["attempt"]==2:
                self.assertEqual(n["previous"]["files"][0]["content"],"pass")
                expected={"T1":2,"T2":1}.get(n["id"],0)
                self.assertEqual(len(n["review_notes"]),expected)
                self.assertFalse((self.ws/"Deliveries").exists())
            return "pass" if n["attempt"]==1 else "print(1)"
        self.worker=implement
        self.act("approve",notes={"T1":"保留备注"})
        p=self.wait("ready")
        self.assertEqual([n["attempt"] for n in p["nodes"]],[1,2,2,2,2,1,2])
        self.assertEqual(p["nodes"][1]["note"],"保留备注")
        self.assertEqual(p["repair"]["owners"],["T1","T2"])
        self.assertEqual(len(list(self.ws.glob("Deliveries/*/*"))),1)
        self.assertEqual(len(list(self.db.glob("*/revision-*.json"))),1)
        self.assertTrue(quality.inspect(p)["can_accept"])
        self.act("accept")
    def test_improve_routes_without_manual_assignment(self):
        self.act("approve")
        p=self.wait("ready")
        old=Path(p["delivery"])
        self.worker=lambda p,n:"status = 1"
        self.lead=lambda p,n:dict(instructions=[dict(task="T2",fix="增加状态")],additions=[])
        self.act("improve",note="查看采集状态")
        p=self.wait("ready")
        self.assertEqual([n["attempt"] for n in p["nodes"][1:5]],[1,2,2,2])
        self.assertEqual((old/"software/a2.py").read_text("utf8"),"pass")
        self.assertEqual((Path(p["delivery"])/"software/a2.py").read_text("utf8"),"status = 1")
        self.assertEqual(p["nodes"][-1]["role"],"review")
        self.assertEqual(p["supplements"],["查看采集状态"])
    def test_broken_source_overrules_review(self):
        self.worker=lambda p,n:"if (" if n["id"]=="T2" and n["attempt"]==1 else "pass"
        self.act("approve")
        p=self.wait("ready")
        self.assertEqual(p["repair"]["owners"],["T2"])
        self.assertEqual(p["nodes"][5]["attempt"],1)
        self.assertIn("software/a2.py",p["incidents"][0]["problem"])
        self.assertEqual(p["validation"]["revision"],quality.fingerprint(p))
    def test_add_missing_file_when_original_list_is_fixed(self):
        self.review=lambda p,n:ok(additions=[dict(task="T2",path="software/main.py")]) if n["attempt"]==1 else ok()
        self.act("approve")
        p=self.wait("ready")
        self.assertTrue((Path(p["delivery"])/"software/main.py").is_file())
        for path in ("fpga/test.v","software/../file","software/a1.py","software/A1.py","software/f.exe"):
            with self.assertRaises(ValueError):repair.additions(p,[dict(task="T2",path=path)])
    def test_same_source_architect_then_halt_and_explicit_continue(self):
        self.review=lambda p,n:reject("T1")
        self.act("approve")
        p=self.wait("changes")
        self.assertEqual([i for i,_ in self.calls].count("coordinate"),1)
        self.assertEqual(p["repair"]["round"],2)
        self.assertEqual(p["hold"]["kind"],"limit")
        self.assertNotIn("delivery",p)
        self.assertFalse((self.ws/"Deliveries").exists())
        with self.assertRaises(ValueError):self.act("accept")
        with self.assertRaises(ValueError):self.e.action(self.pid,"repair",dict(rev=0))
        self.review=lambda p,n:ok()
        self.act("repair")
        self.assertTrue(quality.inspect(self.wait("ready"))["can_accept"])
    def test_unchanged_code_cannot_pass_by_changing_review_alone(self):
        self.review=lambda p,n:reject("T1") if n["attempt"]==1 else ok()
        self.act("approve")
        p=self.wait("changes")
        self.assertIn("hold",p)
        self.assertNotIn("delivery",p)
        self.assertFalse(quality.inspect(p)["can_accept"])
    def test_external_need_is_forwarded(self):
        self.review=lambda p,n:ok() if p.get("supplements") else reject("T2",needs="请补充屏幕型号。")
        self.act("approve")
        self.assertEqual(self.wait("changes")["hold"]["kind"],"input")
        self.act("repair",note="指定型号")
        self.assertEqual(self.wait("ready")["supplements"],["指定型号"])
    def test_budget_survives_progress(self):
        self.worker=lambda p,n:"value = "+str(n["attempt"])
        self.review=lambda p,n:reject("T2")
        self.act("approve")
        p=self.wait("changes")
        self.assertEqual(p["repair"]["round"],5)
        self.assertEqual(p["nodes"][-1]["attempt"],6)
        self.assertEqual(p["nodes"][5]["attempt"],1)
    def test_stop_restart_preserves_notes_and_invalidates_old_build(self):
        self.review=lambda p,n:reject("T1") if n["attempt"]==1 else ok()
        self.worker=lambda p,n:"value = "+str(n["attempt"])
        started=threading.Event()
        def pause(p,n,notify,token):
            if n["id"]=="T1" and n["attempt"]==2:
                started.set();token.wait(4)
            return self.model(p,n,notify,token)
        self.e.execute=pause
        self.p["build"]=dict(source="old")
        self.act("approve")
        self.assertTrue(started.wait(4))
        self.act("stop")
        p=self.wait("paused")
        self.assertNotIn("build",p)
        self.assertTrue(p["nodes"][1]["review_notes"])
        self.e.close()
        self.e=engine.Engine(self.db,self.model)
        self.addCleanup(self.e.close)
        self.p=self.e.jobs[self.pid]
        self.act("resume")
        self.assertEqual(self.wait("ready")["nodes"][1]["attempt"],3)
    def test_legacy_zip_adoption_is_separate_and_needs_approval(self):
        self.act("approve")
        p=self.wait("ready")
        archive=self.root/"sample.zip";archive.write_bytes(self.e.bundle(self.pid))
        source=quality.archive(archive)
        source["quality"]["issues"]=reject("T1")["issues"]
        pid=self.e.adopt(source,dict(goal="修复",workspace=str(self.ws)))
        q=self.e.jobs[pid]
        self.assertNotEqual(q["id"],p["id"])
        self.assertEqual(q["status"],"approval")
        self.assertEqual([n["state"] for n in q["nodes"][1:-1]],["pending","done","pending","pending","done"])
        self.assertNotIn("build",q)
        self.assertNotIn("delivery",q)
        self.assertFalse(self.e.dispatch(pid,"T1"))
        source["nodes"][0]["paths"]=["software/../outside.py"]
        with self.assertRaises(ValueError):self.e.adopt(source,dict(goal="无效"))
    def test_closure_evidence_unavailable_when_simulator_fails(self):
        def fail(p,t,c,n,r):r["blocked"]="无法使用仿真工具"
        with patch("verification.simulate",side_effect=fail):
            self.act("approve")
            p=self.wait("ready")
            self.assertEqual(p["hold"]["kind"],"tool")
            self.assertFalse(quality.inspect(p)["can_accept"])
            self.assertNotIn("delivery",p)
            with self.assertRaises(ValueError):self.act("accept")
        self.act("repair")
        self.assertTrue(quality.inspect(self.wait("ready"))["can_accept"])

class Verification(unittest.TestCase):
    def test_source_map_json_and_html(self):
        files=[dict(path="frontend/a.html",content='<script src="missing.js"></script>'),dict(path="frontend/a.json",content="{")]
        p=dict(nodes=[{},dict(id="T1",paths=[f["path"] for f in files],result=dict(files=files)),{}])
        self.assertEqual([i["task"] for i in verification.static(p)["issues"]],["T1","T1"])
    def test_assertion_wins_over_zero_exit(self):
        self.assertTrue(verification.failure(0,"PASS first\nFAIL tb: timing\n","tb"))
        self.assertTrue(verification.failure(0,"normal exit","tb"))
        self.assertFalse(verification.failure(0,"PASS tb: test passed","tb"))
        self.assertTrue(verification.failure(1,"PASS tb","tb"))
    def test_a_failing_bench_cannot_be_removed_to_pass(self):
        p=dict(nodes=[{},dict(id="T1",paths=["fpga/tb.v"],role="fpga",result=dict(files=[])),{}],
               repair=dict(benches={"tb_test":"fpga/tb.v"}))
        proof=verification.static(p)
        verification.simulate(p,{},threading.Event(),lambda m:None,proof)
        self.assertEqual(proof["issues"][0]["task"],"T1")
    def test_local_tool_constraints(self):
        for text in ('$fopen("test")','$system("cmd")','\x60include "other"','import "DPI-C"','\x60define X ok'):
            self.assertFalse(verification.check_hdl(text))
        self.assertTrue(verification.check_hdl('module tb; initial begin $display("PASS"); $finish; end endmodule'))
    def test_native_recipe_and_timing_gate(self):
        from test_quality import Quality
        case=Quality()
        case.setUp()
        self.addCleanup(case.doCleanups)
        p=case.p
        sources,script=verification.native_recipe(p)
        self.assertEqual(len(sources),3)
        self.assertIn("run all",script)
        def tool(exe,args,cwd,token,timeout):
            (cwd/"sample.fs").write_text("unit fixture")
            (cwd/"sample.tr.html").write_text("Slack -0.020")
            return 0,"finished"
        proof=verification.static(p)
        with patch("verification.command",side_effect=tool):
            verification.build(p,{"gowin":"test"},threading.Event(),lambda m:None,proof)
        self.assertEqual(proof["issues"][0]["task"],"T1")
        self.assertNotIn("candidate",proof)
        p["nodes"][1]["result"]["files"][2]["content"]+="\nsource cmd.tcl"
        with self.assertRaises(ValueError):verification.native_recipe(p)
