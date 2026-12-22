"""Integration tests for independent copies, upstream corrections and recovery."""
import io, json, tempfile, threading, time, unittest, zipfile
from pathlib import Path
from unittest.mock import patch
import engine, shared, team, verification, quality
from test_repair import ok

def plan():
    tasks=[("hardware","ports.csv",[]),("firmware","serial.h",["T1"]),("software","host.py",["T1"]),
           ("mechanical","outline.csv",[]),("qa","check.py",["T2","T3"])]
    return dict(contract="UART 采集板",acceptance="核对两端波特率",tasks=[
        dict(id=f"T{i}",role=role,brief=path,title=path,check="接口",depends=deps,paths=[path])
        for i,(role,path,deps) in enumerate(tasks,1)])

def report(**changes):
    data=dict(action="submit",decision="八位数据",summary="已实现",verification="静态检查",risks="")
    data.update(changes)
    return data

def replace(desk,body):
    path=desk.n["paths"][0]
    desk.call("rosette_write",dict(path=path,offset=0,remove=len(desk.own.get(path,"")),content=body))

def inputs(desk):
    return {name:desk.call("rosette_read",dict(path=name,offset=0))["content"] for name in desk.owners}

def basic(desk,remember):
    inputs(desk)
    replace(desk,"# source")
    return report()

class Collaboration(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        # Match Desktop.create, including when TEMP is a Windows short path.
        root=Path(folder.name).resolve(strict=True)
        self.db=root/"records"
        self.ws=root/"product"
        self.ws.mkdir()
        self.plan=plan()
        self.open()
        self.key=self.e.create(dict(workspace=str(self.ws),goal="采集",limit=3,documents={}))
        self.wait("approval")
    def open(self):
        def execute(p,n,notify,cancel):
            if n["id"]=="plan":return self.plan
            if n["id"]=="review":
                team.prompt(p,n)
                return ok()
            if n["id"]=="coordinate":return dict(instructions=[])
            if n["id"]=="clarify_interface":return dict(answer="需要板卡版本",revise=False,needs="已修订 3 次，请核对板卡版本")
            return dict(summary="普通",verification="检查",risks="",files=[dict(path=k,content="# source") for k in n["paths"]])
        self.e=engine.Engine(self.db,execute)
        self.e.worker=basic
        self.addCleanup(self.e.close)
    def wait(self,state):
        end=time.monotonic()+8
        while time.monotonic()<end:
            with self.e.lock:
                p=self.e.jobs[self.key]
                if p["status"]==state:
                    self.p=p
                    return
                if p["status"] in ("failed","changes","done","ready"):break
            time.sleep(.015)
        self.fail((p["status"],p["events"][:7]))
    def act(self,op,**kw):
        self.e.action(self.key,op,dict(rev=self.p["rev"],**kw))
    def approve(self,fn=basic,**kw):
        self.e.worker=fn
        self.act("approve",collaboration=True,**kw)
    def test_cross_discipline_rework_cancels_old_firmware_and_protects_independent_mechanics(self):
        started=threading.Event()
        cancelled=threading.Event()
        def worker(desk,remember):
            n=desk.n
            prompt,schema=team.prompt(desk.p,n)
            self.assertEqual(schema,shared.REPORT)
            hardware="hardware/ports.csv"
            source=inputs(desk)
            match n["id"]:
                case "T1":
                    if n["attempt"]==1:body="TX,PA9\n"
                    else:
                        self.assertIn("baud",n["review_notes"][0]["fix"])
                        self.assertEqual(desk.own[hardware],"TX,PA9\n")
                        body="TX,PB6\nbaud,115200\n"
                case "T2":
                    if n["attempt"]==1:
                        replace(desk,"// stale")
                        started.set()
                        self.assertTrue(desk.token.wait(4))
                        cancelled.set()
                        return report()
                    self.assertNotIn(n["paths"][0],desk.own)
                    self.assertIn("PB6",source[hardware])
                    body="#define TX PB6\n#define BAUD "+source[hardware].split("baud,")[1]
                case "T3":
                    if "baud" not in source[hardware]:
                        self.assertTrue(started.wait(3))
                        return report(action="request",target="T1",path=hardware,reason="缺少 baud，请明确波特率")
                    body="BAUD = "+source[hardware].split("baud,")[1]
                case "T4":
                    self.assertFalse(source)
                    body="width,42\n"
                case "T5":
                    self.assertIn("115200",source["firmware/serial.h"])
                    self.assertIn("115200",source["software/host.py"])
                    self.assertEqual(source[hardware],"TX,PB6\nbaud,115200\n")
                    body="assert 115200 == 115200\n"
            replace(desk,body)
            if n["id"]=="T2":
                return report(bindings=[dict(source=hardware,source_line="baud,115200",path="firmware/serial.h",
                                             line="#define BAUD 115200",value="115200")])
            return report(decision="UART 115200" if n["id"]=="T1" and n["attempt"]>1 else "已核对")
        self.approve(worker)
        self.wait("ready")
        self.assertTrue(cancelled.is_set())
        self.assertEqual([n["attempt"] for n in self.p["nodes"][1:]], [2,2,2,1,1,1])
        self.assertEqual(self.p["requests"][0]["answer"],"UART 115200")
        self.assertEqual(self.p["nodes"][5]["receipt"]["inputs"],dict(T1=2,T2=1,T3=1))
        self.assertEqual(shared.audit(self.p),5)
        self.assertTrue(any("原文匹配" in check for check in self.p["validation"]["checks"]))
        current=shared.source(self.p)
        self.assertNotIn("stale",(current/"firmware/serial.h").read_text())
        self.assertEqual((current/"firmware/serial.h").read_bytes(),(Path(self.p["delivery"])/"firmware/serial.h").read_bytes())
        with zipfile.ZipFile(io.BytesIO(self.e.bundle(self.key))) as pack:
            m=json.loads(pack.read(".rosette-report.json"))
            self.assertEqual(len(m["handoffs"]),5)
            self.assertNotIn("session",json.dumps(m))
        self.assertIn("UART 115200",quality.consultation(self.p,"lead","接口",[])[0])
        self.assertTrue(quality.inspect(self.p)["can_accept"])
    def test_long_file_middle_is_visible_and_private_draft_never_published(self):
        def worker(desk,remember):
            if desk.n["id"]=="T1":
                path=desk.n["paths"][0]
                body="a"*76000+"PA9,115200\n"+"z"*73000
                replace(desk,body)
                self.assertFalse((shared.source(desk.p)/path).exists())
            else:
                if desk.n["id"]=="T2":
                    part=desk.call("rosette_read",dict(path="hardware/ports.csv",offset=76000))
                    self.assertTrue(part["content"].startswith("PA9,115200"))
                    self.assertNotIn("PA9,115200",team.prompt(desk.p,desk.n)[0])
                return basic(desk,remember)
            return report()
        self.approve(worker)
        self.wait("ready")
        self.assertIn("hardware/ports.csv",self.p["nodes"][2]["receipt"]["reads"])
    def test_manual_and_dynamic_prerequisites(self):
        def worker(desk,remember):
            if desk.n["id"]=="T3" and "T2" not in desk.inputs:
                return report(action="depend",target="T2",path="firmware/serial.h",reason="需核对驱动宏")
            return basic(desk,remember)
        self.approve(worker,dependencies={"T4":["T2"]})
        self.wait("ready")
        self.assertEqual(self.p["nodes"][3]["depends"],["T1","T2"])
        self.assertEqual(self.p["nodes"][4]["receipt"]["inputs"],dict(T1=1,T2=1))
        self.assertEqual(self.p["nodes"][2]["attempt"],1)
        self.assertEqual(set(self.p["nodes"][-1]["depends"]),{"T4","T5"})
    def test_bad_edges_refused_before_any_workspace_writes(self):
        for item in ({"T1":["T2"]},{"T5":["T5"]},{"review":["T3"]},{"T2":["plan"]}):
            with self.assertRaises(ValueError):self.approve(dependencies=item)
        self.assertEqual(self.p["status"],"approval")
        self.assertFalse(list(self.ws.iterdir()))
    def test_literal_comparison_refuses_wrong_values_and_substrings(self):
        files={"a":"tx,PA9","b":"TX = PA9;"}
        entry=dict(source="a",source_line="tx,PA9",path="b",line="PA9",value="PA9")
        self.assertEqual(shared.compare(files,[entry],["a"],["b"]),[entry])
        for invalid in ("PA90","PA8","XPA9",""):
            with self.assertRaises(ValueError):shared.compare(dict(files,b=invalid),[entry],["a"],["b"])
        with self.assertRaises(ValueError):shared.compare(files,[entry],[],["b"])
        with self.assertRaises(ValueError):shared.compare(files,[entry],["a"],["c"])
    def test_tool_scope_external_changes_and_digest(self):
        self.approve()
        self.wait("ready")
        n=self.p["nodes"][2].copy()
        with tempfile.TemporaryDirectory() as folder:
            desk=shared.Copy(self.p,n,folder,lambda x:None,lambda x:None,threading.Event(),{})
            for path in ("hardware/ports.csv","../escape","C:/test.txt","firmware/not-mine.h"):
                with self.assertRaises(ValueError):desk.call("rosette_write",dict(path=path,offset=0,remove=0,content="x"))
            with self.assertRaises(ValueError):desk.call("rosette_read",dict(path="mechanical/outline.csv",offset=0))
            with self.assertRaises(ValueError):desk.call("rosette_check",dict(mode="xsim"))
            replace(desk,"new")
            with self.assertRaisesRegex(ValueError,"前置"):desk.finish(report())
            inputs(desk)
            (Path(folder)/"hardware/ports.csv").write_bytes(b"altered")
            with self.assertRaisesRegex(ValueError,"外部修改"):desk.finish(report())
        file=shared.source(self.p)/"hardware/ports.csv"
        file.write_bytes(b"wrong")
        with self.assertRaises(ValueError):shared.audit(self.p)
        with self.assertRaisesRegex(ValueError,"过期"):shared.commit(self.p,n,{},dict(inputs=dict(T1=100)))
        shared.snapshot(self.p)
        self.assertEqual(file.read_bytes(),b"wrong")
        self.assertEqual(shared.audit(self.p),5)
    def test_pause_persistent_checkpoint_and_isolation(self):
        done=threading.Event()
        def pause(desk,remember):
            if desk.n["id"]!="T1":return basic(desk,remember)
            remember(dict(id="private-session",counts={},model=""))
            replace(desk,"TX,PA9\n")
            done.set()
            desk.token.wait(5)
            return report()
        self.approve(pause)
        self.assertTrue(done.wait(4))
        self.act("stop")
        self.wait("paused")
        self.assertFalse((shared.source(self.p)/"hardware/ports.csv").exists())
        self.assertNotIn("private-session",json.dumps(self.e.view(self.key)))
        self.e.close()
        self.open()
        self.p=self.e.jobs[self.key]
        def resume(desk,remember):
            if desk.n["id"]!="T1":return basic(desk,remember)
            self.assertEqual(desk.n["session"]["id"],"private-session")
            desk.call("rosette_write",dict(path="hardware/ports.csv",offset=7,remove=0,content="baud,9600"))
            return report()
        self.e.worker=resume
        self.act("resume")
        self.wait("ready")
        self.assertEqual((shared.source(self.p)/"hardware/ports.csv").read_bytes(),b"TX,PA9\nbaud,9600")
        other=dict(self.p,id="0"*16)
        shared.snapshot(other)
        self.assertNotEqual(shared.source(other).parent,shared.source(self.p).parent)
    def test_repeated_requests_stop_and_resume_with_answer(self):
        def worker(desk,remember):
            if desk.n["id"]=="T2" and not desk.p.get("supplements"):
                inputs(desk)
                return report(action="request",target="T1",path="hardware/ports.csv",reason="请核对板卡版本")
            return basic(desk,remember)
        self.approve(worker)
        self.wait("failed")
        self.assertEqual(len(self.p["requests"]),3)
        self.assertIn("3 次",self.p["interface_help"])
        self.assertFalse(self.p.get("delivery"))
        self.act("resume",note="板卡 V3")
        self.wait("ready")
        self.assertEqual(self.p["nodes"][4]["attempt"],1)
    def test_interface_explanation_preserves_work_and_draft(self):
        original=self.e.execute
        def explain(p,n,notify,cancel):
            if n["id"]!="clarify_interface":return original(p,n,notify,cancel)
            self.assertIn("115200",team.prompt(p,n)[0])
            self.assertEqual(n["role"],"hardware")
            return dict(answer="波特率为 115200",revise=False,needs="")
        def worker(desk,remember):
            if desk.n["id"]=="T1":
                replace(desk,"baud,115200")
                return report()
            if desk.n["id"]=="T2":
                inputs(desk)
                if not desk.p.get("requests"):
                    replace(desk,"// draft")
                    return report(action="ask",target="T1",path="hardware/ports.csv",reason="请核实串口参数")
                self.assertEqual(desk.own["firmware/serial.h"],"// draft")
                self.assertIn("115200",desk.p["requests"][-1]["answer"])
            return basic(desk,remember)
        self.e.execute=explain
        self.approve(worker)
        self.wait("ready")
        self.assertEqual([self.p["nodes"][i]["attempt"] for i in (1,2,3)],[1,2,1])
    def test_architect_resolves_repeated_request_without_another_rewrite(self):
        original=self.e.execute
        def explain(p,n,notify,cancel):
            if n["id"]!="clarify_interface":return original(p,n,notify,cancel)
            self.assertEqual(n["role"],"lead")
            self.assertIn("架构师",team.prompt(p,n)[0])
            return dict(answer="沿用当前接口",revise=False,needs="")
        def worker(desk,remember):
            if desk.n["id"]=="T2" and not any(r["action"]=="arbitrate" for r in desk.p.get("requests",[])):
                inputs(desk)
                return report(action="request",target="T1",path="hardware/ports.csv",reason="请核对接口")
            return basic(desk,remember)
        self.e.execute=explain
        self.approve(worker)
        self.wait("ready")
        self.assertEqual(self.p["nodes"][1]["edition"],4)
        self.assertEqual(self.p["requests"][-1]["answer"],"沿用当前接口")
    def test_scoped_decisions(self):
        import design
        self.approve()
        self.wait("ready")
        self.act("decision",task="T2",note="确认波特率",scope="project")
        item=self.p["incidents"][0]
        self.assertEqual(len(design.lessons([self.p],self.p,"lead")),1)
        self.assertFalse(design.lessons([self.p],dict(self.p,id="other"),"lead"))
        with self.assertRaises(ValueError):self.act("decision",task="T2",note="duplicate")
        self.act("lesson",task=item["id"],note="",scope="project")
        self.assertFalse(design.lesson_sources(self.e.jobs.values(),self.p,"lead"))
    def test_required_tool_block_and_recheck(self):
        self.p["nodes"][3]["paths"]=["software/host.js"]
        self.e.tool_provider=lambda:{}
        self.approve(required_checks={"node":True})
        self.wait("ready")
        self.assertEqual(self.p["hold"]["kind"],"tool")
        with self.assertRaises(ValueError):self.act("accept")
        self.e.tool_provider=lambda:{"node":"node.exe"}
        with patch("verification.command",return_value=(0,"")):
            self.act("repair")
            self.wait("ready")
        self.assertTrue(quality.inspect(self.p)["can_accept"])
        self.p["nodes"][3]["result"]["files"][0]["content"]+="// changed"
        self.assertFalse(quality.inspect(self.p)["can_accept"])
    def test_tool_error_returns_only_to_owner_and_dependents(self):
        self.p["nodes"][3]["paths"]=["software/host.js"]
        self.e.tool_provider=lambda:{"node":"node.exe"}
        def worker(desk,remember):
            if desk.n["id"]=="T3":
                inputs(desk)
                if desk.n["attempt"]==1:replace(desk,"const = ;")
                else:
                    self.assertIn("SyntaxError",desk.n["review_notes"][0]["reason"])
                    replace(desk,"const port = 5;")
                return report()
            return basic(desk,remember)
        with patch("verification.command",side_effect=[(1,"SyntaxError"),(0,"")]):
            self.approve(worker,required_checks={"node":True})
            self.wait("ready")
        self.assertEqual([t["attempt"] for t in self.p["nodes"][1:-1]],[1,1,2,1,2])
        self.assertTrue(quality.inspect(self.p)["can_accept"])
    def test_read_required_before_submission_and_compatible_resume(self):
        def bad(desk,remember):
            replace(desk,"# submitted too early")
            return report()
        self.approve(bad)
        self.wait("failed")
        self.assertEqual(self.p["nodes"][2]["attempt"],3)
        self.assertIn("前置",self.p["nodes"][2]["error"])
        self.act("resume",compatibility=True)
        self.wait("ready")
        self.assertFalse(self.p["collaboration"])
    def test_private_static_failure_corrected_in_same_session(self):
        def worker(desk,remember):
            if desk.n["id"]=="T3":
                inputs(desk)
                if desk.n["attempt"]==1:
                    remember(dict(id="history"))
                    replace(desk,"if )")
                    return report()
                self.assertEqual(desk.n["session"]["id"],"history")
                self.assertIn("检查未通过",desk.n["retry_hint"])
                self.assertIn("if )",desk.own["software/host.py"])
            return basic(desk,remember)
        self.approve(worker)
        self.wait("ready")
        self.assertEqual(self.p["nodes"][3]["attempt"],2)
        self.assertEqual(self.p["nodes"][3]["edition"],1)
    def test_real_metadata_checks(self):
        name="firmware/project.uvprojx"
        xml="<Project><Targets><Target><Groups><Group><Files><File><FilePath>src/main.c</FilePath></File></Files></Group></Groups></Target></Targets></Project>"
        task=self.p["nodes"][2]
        task["paths"]=[name,"firmware/board.ioc","firmware/src/main.c"]
        task["result"]=dict(files=[dict(path=name,content=xml),dict(path="firmware/board.ioc",content="x")])
        self.p["collaboration"]=True
        proof=verification.static(self.p)
        self.assertEqual([x["task"] for x in proof["issues"]],["T2","T2"])
        task["result"]["files"][1]["content"]="Mcu.Name=STM32F407\nMcu.Package=LQFP100"
        task["result"]["files"].append(dict(path="firmware/src/main.c",content="int main(){}"))
        self.assertFalse(verification.static(self.p)["issues"])
        with self.assertRaises(ValueError):verification.keil_sources(name,"<!DOCTYPE Project>"+xml,{})
    def test_failed_publication_does_not_unlock_review(self):
        with patch("shared.put",side_effect=OSError("磁盘不可用")):
            with self.assertRaises(OSError):self.approve()
        self.assertEqual(self.p["status"],"approval")
        self.assertFalse(self.p.get("shared"))
        self.approve()
        self.wait("ready")

if __name__=="__main__":unittest.main()
