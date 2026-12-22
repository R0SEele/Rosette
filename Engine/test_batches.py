"""Delivery checkpoints, strict assembly, recovery, dependency and review coverage."""
import copy, json, tempfile, threading, time, unittest
from pathlib import Path
from unittest.mock import patch
import batches, engine, quality, repair, team
from storage import Store

A,B="software/one.py","software/two.py"
def file(path,content,offset=0,complete=True):
    return dict(path=path,content=content,offset=offset,complete=complete)

def work(*files):
    return dict(files=list(files),summary="实现接口",verification="待联调",risks="")

def review(issues=None):
    return dict(passed=not issues,summary="检查",issues=issues or [],pending="",additions=[],needs="")

def context(p,n):
    return json.loads(team.prompt(p,n)[0].split("\n项目输入\n",1)[1])

class Batches(unittest.TestCase):
    def setUp(self):
        self.n=dict(paths=[A,B],role="software")

    def test_original_threshold_and_complete_file(self):
        for left,right in ((32000,8000),(32000,8001),(60001,46000)):
            out,partial=batches.collect(work(file(B,"b"*right),file(A,"a"*left)),self.n)
            self.assertIsNone(partial)
            self.assertEqual([len(f["content"]) for f in out["files"]],[left,right])

    def test_boundaries_do_not_mutate_progress(self):
        initial="def 计算():\r\n"
        _,state=batches.collect(work(file(A,initial,complete=False),file(B,"pass")),self.n)
        n=dict(self.n,partial=state)
        before=copy.deepcopy(state)
        for item in (file(B,"change"),file("software/c.py","data"),file(A,"bad",1),
                     file(A,initial,len(initial)),file(A,"\x00",len(initial)),file(A,"x",True),
                     file(A,"x",len(initial),"false"),file(A,"x"*160001,len(initial))):
            with self.assertRaises(ValueError):batches.collect(work(item),n)
            self.assertEqual(state,before)
        out,rest=batches.collect(work(file(A,"    return 7\n",len(initial))),n)
        self.assertIsNone(rest)
        self.assertEqual(out["files"][0]["content"],initial+"    return 7\n")
        self.assertEqual(set(out["files"][0]),{"path","content"})

class Recovery(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base=Path(temp.name)
        self.ws=self.base/"project";self.ws.mkdir()
        self.db=self.base/"data"
        self.calls=[]
        self.worker=lambda n,c: work(file(A,"pass"),file(B,"pass"))
        def execute(p,n,notify,stop):
            self.calls.append(n["id"])
            c=context(p,n)
            if n["id"]=="plan":
                return dict(contract="接口",acceptance="交付",tasks=[
                    dict(id="T1",role="software",title="主程序",brief="实现",check="检查",depends=[],paths=[A,B]),
                    dict(id="T2",role="qa",title="检查",brief="测试",check="核对",depends=["T1"],paths=["qa/test.py"])])
            if n["id"]=="review":return review()
            if n["id"]=="T2":
                self.assertEqual(len(c["handoffs"]["T1"]["files"]),2)
                return work(file("qa/test.py","pass"))
            return self.worker(n,c)
        self.execute=execute
        self.open()
        self.key=self.e.create(dict(goal="分批交付",workspace=str(self.ws),documents={}))
        self.wait("approval")

    def open(self):
        self.store=Store(self.db)
        self.e=engine.Engine(self.db,self.execute,store=self.store)

    def tearDown(self):
        self.e.close();self.store.close()

    def wait(self,status):
        for _ in range(450):
            with self.e.lock:
                p=self.e.jobs[self.key]
                if p["status"]==status:return copy.deepcopy(p)
            time.sleep(.015)
        self.fail(p["events"][:8])

    def act(self,op):
        self.e.action(self.key,op,dict(rev=self.e.jobs[self.key]["rev"]))

    def test_sqlite_restart_guard_and_exact_final_delivery(self):
        prefix="# 中文\r\n"+"#a\n"*15000+"def f():\n"
        def first(n,c):
            if n["attempt"]==1:return work(file(A,prefix,complete=False),file(B,"value=3\n"))
            raise ValueError("network offline")
        self.worker=first
        self.act("approve");p=self.wait("failed")
        self.assertEqual(self.calls,["plan","T1","T1"])
        self.assertFalse(quality.files_of(p))
        self.assertFalse((self.ws/"Deliveries").exists())
        info=self.e.view(self.key)["project"]["nodes"][1]
        self.assertIn("1/2",info["batch_progress"]);self.assertNotIn("partial",info)
        self.e.close();self.store.close();self.open()
        def second(n,c):
            self.assertEqual(c["assignment"]["paths"],[A])
            self.assertEqual(c["batch"]["completed"],[B])
            self.assertEqual(c["batch"]["offsets"],{A:len(prefix)})
            self.assertTrue(c["batch"]["saved_tails"][A].endswith("def f():\n"))
            if n["attempt"]==3:return work(file(A,"bogus",0))
            return work(file(A,"    return 123\n",len(prefix)))
        self.worker=second
        self.act("resume");p=self.wait("ready")
        self.assertEqual(self.calls,["plan","T1","T1","T1","T1","T2","review"])
        self.assertNotIn("partial",p["nodes"][1])
        self.assertEqual((Path(p["delivery"])/A).read_bytes(),(prefix+"    return 123\n").encode())
        self.assertEqual((Path(p["delivery"])/B).read_bytes(),b"value=3\n")

    def test_malformed_reply_then_small_batches_and_reset(self):
        def worker(n,c):
            if n["attempt"]==1:raise ValueError("未返回有效的结构化结果")
            self.assertEqual(len(c["assignment"]["paths"]),1)
            return work(file(c["assignment"]["paths"][0],"pass"))
        self.worker=worker
        with patch.object(batches,"MAX_BATCHES",1):
            self.act("approve")
            p=self.wait("failed")
        self.assertEqual(batches.pending(p["nodes"][1]),[B])
        repair.invalidate(p,{"T1"},[])
        self.assertNotIn("partial",p["nodes"][1])
        self.act("resume")
        self.assertEqual(self.wait("ready")["nodes"][1]["attempt"],3)

    def test_resume_old_failure(self):
        self.worker=lambda n,c:(_ for _ in ()).throw(ValueError("单任务交付超过 4 万字符，请缩小范围"))
        self.act("approve");self.wait("failed")
        def worker(n,c):
            self.assertNotIn("缩小范围",str(c))
            self.assertEqual(len(c["assignment"]["paths"]),1)
            return work(file(c["assignment"]["paths"][0],"pass"))
        self.worker=worker
        self.act("resume");self.wait("ready")

    def test_cancel_inflight_chunk(self):
        started=threading.Event()
        def execute(p,n,notify,token):
            if n["id"]!="T1":return self.execute(p,n,notify,token)
            if n["attempt"]==1:return work(file(A,"pass"))
            if n["attempt"]==2:
                started.set();token.wait(5)
                return work(file(B,"stale"))
            return work(file(B,"pass"))
        self.e.execute=execute
        self.act("approve");self.assertTrue(started.wait(5))
        self.act("stop");p=self.wait("paused")
        self.assertEqual(batches.pending(p["nodes"][1]),[B])
        self.act("resume");p=self.wait("ready")
        self.assertEqual(quality.files_of(p)[B],"pass")

    def test_large_review_complete_coverage_and_blocker(self):
        p=self.wait("approval")
        files={}
        for n in p["nodes"][1:-1]:
            for k in n["paths"]:files[k]="#"+"x"*154999
            n["result"]=team.validate_work(work(*(file(k,files[k]) for k in n["paths"])),n)
        count=[];seen=[]
        def read(p,n,notify,token):
            c=context(p,n)
            if "review_overview" in n:
                self.assertIn("reviews",c)
                count.append("final")
                return review()
            for r in c["handoffs"].values():
                for item in r["files"]:
                    self.assertEqual(item["content"],files[item["path"]])
                    seen.append(item["path"])
            if A in n["review_files"]:return review([dict(task="T1",reason="缺入口",fix="补入口")])
            return review()
        out=batches.review(read,p,p["nodes"][-1],lambda _:None,threading.Event())
        self.assertCountEqual(seen,list(files))
        self.assertEqual(count,["final"])
        self.assertFalse(out["passed"]);self.assertEqual(out["issues"][0]["task"],"T1")
