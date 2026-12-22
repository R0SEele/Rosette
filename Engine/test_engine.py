import copy, io, tempfile, time, unittest, zipfile, threading
from engine import Engine
import team

def plan():
    return {"contract":"mm","acceptance":"example","tasks":[
        dict(id=f"T{i}",role="software",title="module",brief="text",check="test",depends=deps,paths=[f"src/test{i}.py"])
        for i,deps in enumerate([[],[],["T1"]],1)]}

def response(p,n,notify,cancel):
    if n["id"]=="plan":return plan()
    if n["id"]=="review":return dict(summary="ok",passed=True,issues=[],pending="")
    return dict(summary="ok",verification="check",risks="",files=[dict(path=n["paths"][0],content="pass")])

class Test(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.engine=Engine(self.tmp.name,response)
        self.addCleanup(self.engine.close)
    def wait(self,state):
        for _ in range(350):
            with self.engine.lock:
                p=self.engine.jobs[self.pid]
                if p["status"]==state:return copy.deepcopy(p)
            time.sleep(.01)
        self.fail(p["events"])
    def make(self):
        self.pid=self.engine.create({"goal":"test","rules":{"software":"use mm"}})
        p=self.wait("approval")
        self.assertIn("use mm",team.prompt(p,p["nodes"][1])[0])
        return p
    def approve(self):
        p=self.make()
        with self.assertRaises(ValueError):self.engine.action(self.pid,"approve",dict(rev=0))
        self.engine.action(self.pid,"approve",dict(rev=p["rev"]))
    def test_validation(self):
        for path in ("../evil","A:\\bad","/root","dir/AUX.txt","dir/../illegal","foo//x","CON","dir/./test","my.url","src/Test1.py","src/test1.py/child"):
            obj=plan()
            obj["tasks"][1]["paths"]=[path]
            with self.assertRaises(ValueError):team.validate_plan(obj,["software"])
        obj=plan()
        obj["tasks"][0]["depends"]=["T3"]
        with self.assertRaises(ValueError):team.validate_plan(obj,["software"])
    def test_revise(self):
        self.approve()
        p=self.wait("ready")
        self.engine.action(self.pid,"revise",dict(rev=p["rev"],task="T1",note="change"))
        p=self.wait("ready")
        self.assertEqual([n["attempt"] for n in p["nodes"]],[1,2,1,2,2])
        self.assertEqual(1,len(list(self.engine.root.glob("*/revision-*.json"))))
        self.engine.action(self.pid,"accept",dict(rev=p["rev"]))
        p=self.wait("done")
        with zipfile.ZipFile(io.BytesIO(self.engine.bundle(self.pid))) as z:
            self.assertEqual(z.read("deliverables/src/test2.py"),b"pass")
            self.assertIn("REPORT.md",z.namelist())
        self.assertEqual(Engine(self.tmp.name).jobs[self.pid]["status"],"done")
    def test_ownership_failure_and_retry(self):
        def bad(p,n,*args):
            r=response(p,n,*args)
            if n["id"]=="T1":r["files"][0]["path"]="src/test2.py"
            return r
        self.engine.execute=bad
        self.approve()
        p=self.wait("failed")
        self.assertEqual([n["state"] for n in p["nodes"]],["done","failed","done","pending","pending"])
        self.engine.execute=response
        self.engine.action(self.pid,"resume",{})
        p=self.wait("ready")
        self.assertEqual([n["attempt"] for n in p["nodes"]],[1,4,1,1,1])
    def test_blocked_review(self):
        def reject(p,n,*args):
            if n["id"]=="review":return dict(summary="review",passed=False,issues=[dict(task="T1",reason="units",fix="mm")],pending="")
            return response(p,n,*args)
        self.engine.execute=reject
        self.approve()
        p=self.wait("changes")
        with self.assertRaises(ValueError): self.engine.action(self.pid,"accept",dict(rev=p["rev"]))
    def test_stop_and_resume(self):
        def held(p,n,notify,cancel):
            cancel.wait(2)
            return response(p,n,notify,cancel)
        self.engine.execute=held
        self.pid=self.engine.create({"goal":"test"})
        self.engine.action(self.pid,"stop",{})
        self.wait("paused")
        self.engine.execute=response
        self.engine.action(self.pid,"resume",{})
        self.wait("approval")
    def test_parallel_and_handoff(self):
        gate=threading.Barrier(2,timeout=1)
        def work(p,n,notify,cancel):
            if n["id"] in ("T1","T2"):gate.wait()
            if n["id"]=="T3":
                body=team.prompt(p,n)[0].split('"handoffs":')[-1]
                self.assertIn('"T1"',body)
                self.assertNotIn('"T2"',body)
            return response(p,n,notify,cancel)
        self.engine.execute=work
        self.approve()
        self.wait("ready")

if __name__=="__main__":unittest.main()
