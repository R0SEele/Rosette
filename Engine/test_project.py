"""Offline regression tests for task deletion, project recovery and scoped skills."""
import copy, io, tempfile, time, unittest, zipfile
from pathlib import Path
from unittest.mock import patch
from desktop import Desktop
from engine import Engine, draft
import skillhub as hub
import team

def seed(root):
    p=draft(dict(goal="测试主控通信",workspace=str(root),platform="rk",secondary=["stm32"],roles=["robot","firmware","qa"],mode="manual"))
    p["nodes"][0].update(state="done")
    p["status"]="approval"
    for i,(role,deps) in enumerate([("firmware",["plan"]),("robot",["plan"]),("qa",["T1","T2"]),("qa",["T3"])],1):
        p["nodes"].append(team.node("T"+str(i),role,"模块"+str(i),"单测","计数",[role+"/"+str(i)+".txt"],deps))
    p["nodes"].append(team.node("review","review","交叉审查","核对","静态",[],["T4"]))
    return p

def fake_job(p,n,notify,cancel):
    team.prompt(p,n)
    if n["id"]=="review":return dict(summary="ok",passed=True,issues=[],pending="")
    return dict(summary="ok",verification="ok",risks="",files=[dict(path=n["paths"][0],content="pass")])

class Fixture(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        self.ws=self.root/"workspace"
        self.ws.mkdir()
        self.globaldir=self.root/"codex"/"skills"
        mock=patch.object(hub,"LOCAL",self.globaldir)
        mock.start()
        self.addCleanup(mock.stop)
        self.p=seed(self.ws)
        self.k=self.p["id"]
        self.app=Desktop.__new__(Desktop)
        self.e=self.app.engine=Engine(self.root/"data",fake_job)
        self.addCleanup(self.e.close)
        self.e.jobs[self.k]=self.p
        self.e.save(self.p)
    def state(self):
        return self.e.view(self.k)["project"]
    def act(self,op,**kw):
        return self.app.request("action",dict(op=op,id=self.k,rev=self.state()["rev"],**kw))
    def wait(self):
        for _ in range(300):
            p=self.state()
            if p["status"] in ("failed","ready","changes"):
                self.assertEqual(p["status"],"ready",p["events"])
                return p
            time.sleep(.01)
        self.fail("No terminal state")
    def create_skill(self,folder,k="user-skill",content="Custom note"):
        dest=folder/k
        dest.mkdir(parents=True)
        (dest/"SKILL.md").write_text("---\nname: "+k+"\ndescription: local\n---\n"+content,encoding="utf8")

class Deletion(Fixture):
    def test_remove_dependency_and_undo_after_restart(self):
        self.act("remove_task",task="T1",affected=["T1","T3","T4"])
        p=self.state()
        self.assertEqual(p["status"],"approval")
        self.assertEqual(p["roles"],["robot"])
        self.assertEqual(p["nodes"][-1]["depends"],["T2"])
        self.assertIn("excluded_tasks",team.prompt(p,p["nodes"][-1])[0])
        other=Engine(self.e.root)
        other.action(self.k,"undo_remove",dict(rev=p["rev"]))
        self.assertEqual(other.view(self.k)["project"]["nodes"],self.p["nodes"])
    def test_trash_restart_restore_does_not_delete_files(self):
        mark=self.ws/"原文件.txt"
        mark.write_text("original")
        self.act("trash")
        self.assertEqual(self.e.view()["projects"],[])
        self.assertIsNone(self.e.view()["project"])
        other=Engine(self.e.root)
        t=other.view()["trash"][0]
        with self.assertRaises(ValueError):other.action(self.k,"restore",dict(rev=-1))
        other.action(self.k,"restore",dict(rev=t["rev"]))
        self.assertFalse(other.view()["trash"])
        self.assertEqual(other.view()["project"]["nodes"],self.p["nodes"])
        self.assertEqual(mark.read_text(),"original")
    def test_protected_nodes_and_impact(self):
        for key in ("plan","review","T1"):
            with self.assertRaises(ValueError):self.act("remove_task",task=key,affected=[key])
        self.act("remove_task",task="T1",affected=["T1","T3","T4"])
        with self.assertRaises(ValueError):self.act("remove_task",task="T2",affected=["T2"])
    def test_reject_running_stale_and_accepted(self):
        for status in ("planning","stopping","working"):
            self.p["status"]=status
            with self.assertRaises(ValueError):self.act("trash")
            with self.assertRaises(ValueError):self.act("remove_task",task="T4",affected=["T4"])
        self.p["status"]="done"
        with self.assertRaises(ValueError):self.act("remove_task",task="T4",affected=["T4"])
        with self.assertRaises(ValueError):self.e.action(self.k,"trash",dict(rev=-1))
        with self.assertRaises(ValueError):self.e.action(self.k,"trash",{})
    def test_ready_rechecks_review_keeps_previous_version(self):
        self.act("approve")
        p=self.wait()
        file=Path(p["delivery"])/"qa/4.txt"
        self.act("remove_task",task="T4",affected=["T4"])
        q=self.state()
        self.assertEqual(q["status"],"paused")
        self.assertIsNone(q["nodes"][-1]["result"])
        self.assertNotIn("delivery",q)
        self.act("resume")
        new=self.wait()
        self.assertEqual(new["nodes"][-1]["attempt"],2)
        self.assertNotIn("undo_remove",new)
        self.assertFalse((Path(new["delivery"])/"qa/4.txt").exists())
        self.assertTrue(file.exists())

class Skills(Fixture):
    def test_workspace_detects_only_shallow_engineering_files(self):
        self.p.update(platform="other",secondary=[])
        for sub in ("Deliveries","ToolRuns",".hidden","a/b/c"):
            folder=self.ws/sub
            folder.mkdir(parents=True)
            (folder/"test.ioc").touch()
        self.assertEqual(hub.workspace_hints(self.p),{})
        (self.ws/"a/b/private-board.IOC").touch()
        items=hub.inspect_project(self.p)["items"]
        t=next(x for x in items if x["id"]=="rf-stm32")
        self.assertTrue(t["enabled"])
        self.assertIn(".ioc",t["reason"])
        self.assertNotIn("private-board",str(items))
    def test_sharing_one_workspace_does_not_share_choices(self):
        p=seed(self.ws)
        hub.prepare(self.p,{"rf-stm32":False},dispatch=True)
        hub.prepare(p,dispatch=True)
        self.assertIn("rf-stm32",p["skill_installed"])
        self.assertNotIn("rf-stm32",self.p["skill_installed"])
        self.assertFalse(next(i["enabled"] for i in hub.inspect_project(self.p)["items"] if i["id"]=="rf-stm32"))

    def test_platform_and_role_recommendations(self):
        items={x["id"]:x for x in hub.inspect_project(self.p)["items"] if x["enabled"]}
        self.assertEqual(items["rf-stm32"]["roles"],["firmware"])
        self.assertIn("rf-linux",items)
        self.assertIn("rf-test",items)
        self.assertNotIn("rf-renesas",items)
        self.p.update(platform="ra",secondary=[])
        items={x["id"] for x in hub.inspect_project(self.p)["items"] if x["enabled"]}
        self.assertIn("rf-renesas",items)
        self.assertNotIn("rf-stm32",items)
    def test_validates_architect_hints(self):
        self.assertEqual(hub.valid_hints(["rf-renesas","rf-research","../x","unknown","a:","rf-robot",None],"firmware"),["rf-renesas"])
        self.p["nodes"][1]["skill_hints"]=["rf-renesas"]
        t=next(x for x in hub.inspect_project(self.p)["items"] if x["id"]=="rf-renesas")
        self.assertEqual(t["reason"],"架构师建议")
        self.assertTrue(t["enabled"])
    def test_dispatch_installs_once_and_separates_roles(self):
        self.act("approve")
        p=self.wait()
        self.assertFalse(self.globaldir.exists())
        self.assertTrue((self.ws/".agents/skills/rf-stm32/SKILL.md").is_file())
        self.assertIn("rf-stm32",p["nodes"][1]["used_skills"])
        self.assertNotIn("rf-stm32",p["nodes"][2]["used_skills"])
        self.assertEqual([x["name"] for x in hub.guidance(p,"qa")],["rf-test"])
        self.assertEqual(hub.guidance(p,"review"),[])
        self.assertIn("本次安装 0",hub.prepare(p,dispatch=True)["message"])
        self.assertTrue(all(t["assigned"] for t in hub.inspect_project(p)["items"] if t["enabled"]))
    def test_manual_install_switch_and_revision(self):
        self.app.request("skill_setup",dict(id=self.k,rev=0,auto=False,choices={"rf-linux":False},install=False))
        with self.assertRaises(ValueError):self.act("approve")
        self.assertEqual(self.state()["status"],"approval")
        self.assertFalse((self.ws/".agents").exists())
        rev=self.state()["rev"]
        self.assertTrue(self.app.request("skill_setup",dict(id=self.k,rev=rev,auto=False))["ok"])
        self.act("approve")
        p=self.wait()
        self.assertNotIn("rf-linux",p["skill_installed"])
        self.act("revise",task="T1",note="retest")
        self.assertEqual(self.wait()["nodes"][1]["attempt"],2)
    def test_conflict_and_tamper(self):
        root=hub.base_folder(self.p,True)
        self.create_skill(root,"rf-stm32")
        result=hub.prepare(self.p,dispatch=True)
        self.assertFalse(result["ok"])
        self.assertIn("Custom note",(root/"rf-stm32/SKILL.md").read_text())
        self.assertTrue(hub.prepare(self.p,{"rf-stm32":False},dispatch=True)["ok"])
        with (root/"rf-test/SKILL.md").open("a") as f:f.write("edited")
        with self.assertRaises(ValueError):hub.guidance(self.p,"qa")
    def test_personal_and_workspace_skill_opt_in(self):
        self.create_skill(self.globaldir,"embedded-development","user defined")
        self.create_skill(hub.base_folder(self.p,True),"user-script")
        items={i["id"]:i for i in hub.inspect_project(self.p)["items"]}
        self.assertEqual(items["embedded-development"]["status"],"available")
        self.assertFalse(items["user-script"]["enabled"])
        self.assertNotIn("user-script",team.prompt(self.p,self.p["nodes"][0])[0])
        hub.prepare(self.p,{"embedded-development":True,"user-script":True},dispatch=True)
        self.assertIn("user defined",str(hub.guidance(self.p,"firmware")))
        self.assertNotIn("user defined",str(hub.guidance(self.p,"robot")))
        self.assertFalse((self.ws/".agents/skills/embedded-development").exists())
    def test_download_error_halts_dispatch_and_retry(self):
        self.p["goal"]="Playwright 浏览器自动化"
        with patch.object(hub,"download",side_effect=OSError("offline")):
            with self.assertRaisesRegex(ValueError,"offline"):self.act("approve")
        self.assertEqual(self.state()["status"],"approval")
        self.assertFalse((self.ws/".agents/skills/playwright").exists())
        self.assertTrue(hub.prepare(self.p,{"playwright":False},dispatch=True)["ok"])
    def test_hash_checked_archive_and_cleanup(self):
        blob=io.BytesIO()
        k="playwright"
        member="skills-"+hub.LOCK["revision"]+"/skills/.curated/"+k+"/SKILL.md"
        raw=b"---\nname: playwright\ndescription: example\n---\nTest text"
        with zipfile.ZipFile(blob,"w") as z:z.writestr(member,raw)
        root=hub.base_folder(self.p,True)
        with patch.dict(hub.REMOTE,{k:{"SKILL.md":"bad"}}):
            with self.assertRaises(ValueError):hub.install(root,k,blob.getvalue())
        self.assertEqual(list(root.iterdir()),[])
        with patch.dict(hub.REMOTE,{k:{"SKILL.md":hub.sha(raw)}}):
            hub.install(root,k,blob.getvalue())
            self.assertTrue(hub.verify_remote(root/k,k))
            with self.assertRaises(ValueError):hub.install(root,k,blob.getvalue())
    def test_invalid_choices_names_and_lock(self):
        for k in ("../rf-board","missing","c:/path","rf-board"):
            with self.assertRaises(ValueError):hub.prepare(self.p,{k:True},install_now=True)
        self.e.maintaining.add(self.k)
        with self.assertRaises(ValueError):self.act("trash")
        with self.assertRaises(ValueError):self.act("approve")
        self.e.maintaining.clear()
        with self.assertRaises(ValueError):self.e.prepare_skills(self.k,-1,{},True,True)
        self.assertFalse((self.ws/".agents").exists())

if __name__=="__main__":unittest.main()
