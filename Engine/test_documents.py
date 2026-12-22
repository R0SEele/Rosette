"""End-to-end document selection using an isolated workspace and simulated review."""
import io
import json
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
import design
import team
from desktop import Desktop


class Documents(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.ws=self.root/"workspace"
        self.ws.mkdir()
        self.reopen()

    def reopen(self):
        if hasattr(self,"app"):
            self.engine.close()
            self.app.store.close()
        with patch("desktop.it.discover",return_value={}),patch("desktop.runner.version",return_value="test"):
            self.app=Desktop(self.root/"state",managed=True,demo=True)
        self.engine=self.app.engine
        self.addCleanup(self.app.store.close)
        self.addCleanup(self.engine.close)

    def create(self,**params):
        request=dict(workspace=str(self.ws),goal="采集板与上位机",mode="auto",**params)
        pid=self.app.request("create",request)["id"]
        return self.engine.jobs[pid]

    def dispatch(self,p,task):
        self.assertTrue(self.engine.dispatch(p["id"],task))
        for _ in range(300):
            with self.engine.lock:
                if not self.engine.active:break
            time.sleep(.01)
        self.assertNotEqual(p["status"],"failed",p["events"])

    def deliver(self,p):
        self.dispatch(p,"plan")
        self.engine.action(p["id"],"approve",dict(rev=p["rev"]))
        for task in ["T1","T2","T3","T4","review"]:self.dispatch(p,task)
        self.assertEqual(p["status"],"ready")
        return Path(p["delivery"])

    def change(self,p,choices,publish=True):
        return self.app.request("documents",dict(id=p["id"],rev=p["rev"],documents=choices,publish=publish))

    def test_default_and_legacy_are_distinct(self):
        p=self.create()
        self.assertEqual(list(p["documents"]),["readme","overview","manual","delivery"])
        self.assertEqual(set(design.guidance(p)),{"部署步骤","使用步骤","故障排查"})
        old=self.create(template="spec")
        old.pop("documents")
        directory=self.deliver(old)
        self.assertEqual(list(design.outputs(old)),["REPORT.md"])
        self.assertIn("产品需求规格书",(directory/"REPORT.md").read_text("utf8"))
        self.assertIn("静态审查通过",design.report(old))

    def test_all_standard_docs_match_workspace_preview_and_zip(self):
        p=self.create(documents={k:k for k in design.DOCUMENTS})
        directory=self.deliver(p)
        self.assertEqual(len(design.DOCUMENTS),19)
        self.assertEqual(len(design.outputs(p)),19)
        with zipfile.ZipFile(io.BytesIO(self.engine.bundle(p["id"]))) as z:
            for kind,doc in design.DOCUMENTS.items():
                with self.subTest(kind=kind):
                    rendered=self.app.request("preview_document",dict(id=p["id"],kind=kind))["body"]
                    self.assertNotIn("{{",rendered)
                    self.assertEqual(z.read(doc["path"]),rendered.encode())
                    self.assertEqual(z.read(doc["path"]),(directory/doc["path"]).read_bytes())
            self.assertIn("启动采样",z.read("docs/USER_GUIDE.md").decode())
            self.assertIn("验收结论 __________",z.read("docs/ACCEPTANCE.md").decode())
            self.assertIn("firmware/sample.c",z.read("docs/TRACEABILITY.md").decode())
            self.assertIn("docs/USER_GUIDE.md",z.read("README.md").decode())
        self.change(p,{k:"compact" for k in design.DOCUMENTS},False)
        for name,body in design.outputs(p).items():
            self.assertNotIn("{{",body,name)
            self.assertLess(body.count("## 独立审查"),2)

    def test_empty_selection_removes_docs_only_and_preserves_old_copy(self):
        p=self.create()
        original=self.deliver(p)
        self.engine.action(p["id"],"accept",dict(rev=p["rev"]))
        self.change(p,{})
        current=Path(p["delivery"])
        self.assertNotEqual(current,original)
        self.assertEqual(p["status"],"done")
        self.assertTrue((original/"README.md").is_file())
        self.assertFalse(any(current.rglob("*.md")))
        self.assertTrue((current/"firmware/sample.c").is_file())
        manifest=json.loads((current/".rosette-report.json").read_text("utf8"))
        self.assertNotIn("documentation",manifest["review"])
        self.assertEqual(manifest["documents"],[])
        with zipfile.ZipFile(io.BytesIO(self.engine.bundle(p["id"]))) as z:
            self.assertEqual(len(z.namelist()),5)
            self.assertIn(".rosette-report.json",z.namelist())
            self.assertEqual(sum(f.startswith("deliverables/") for f in z.namelist()),4)
        with self.assertRaises(ValueError):self.app.request("preview_report",dict(id=p["id"]))
        self.reopen()
        self.assertEqual(design.outputs(self.engine.jobs[p["id"]]),{})

    def test_adding_after_review_does_not_invent_steps_or_rerun_tasks(self):
        p=self.create(documents={})
        self.deliver(p)
        self.change(p,{"manual":"manual"},False)
        self.assertNotIn("delivery",p)
        self.assertIn("待补充",design.outputs(p)["docs/USER_GUIDE.md"])
        self.assertTrue(all(n["attempt"]==1 for n in p["nodes"]))
        p["nodes"][-1]["result"]["passed"]=False
        self.assertTrue(design.outputs(p)["docs/USER_GUIDE.md"].startswith("> 草稿"))

    def test_immutable_custom_layout_copy_and_removal(self):
        meta=self.app.request("template",dict(name="小组交接单",body="{{文档名称}} / {{项目名称}} / {{使用步骤}} / 内部备注"))
        key=next(k for k in meta["templates"] if k.startswith("user-"))
        p=self.create(documents=dict(readme=key,interfaces="compact"))
        self.app.request("template",dict(key=key,remove=True))
        clone=self.create(source=p["id"],documents=dict(readme="@saved",interfaces="compact"))
        self.assertEqual(p["documents"],clone["documents"])
        folder=self.deliver(clone)
        self.assertIn("内部备注",(folder/"README.md").read_text("utf8"))
        self.assertNotIn("内部备注",(folder/"docs/INTERFACES.md").read_text("utf8"))
        self.assertFalse((folder/"REPORT.md").exists())
        body,schema=team.prompt(clone,clone["nodes"][-1])
        self.assertNotIn("内部备注",body)
        self.assertEqual(set(schema["properties"]["documentation"]["required"]),{"使用步骤","接口细节"})
        self.assertNotIn("documentation",team.REVIEW["properties"])

    def test_no_docs_no_extra_review_fields_and_selection_stays_on_undo(self):
        p=self.create(documents={})
        self.dispatch(p,"plan")
        self.assertFalse(design.guidance(p))
        self.assertEqual(team.prompt(p,p["nodes"][-1])[1],team.REVIEW)
        self.engine.action(p["id"],"remove_task",dict(rev=p["rev"],task="T2",affected=["T2","T4"]))
        p=self.engine.jobs[p["id"]]
        self.change(p,dict(spec="spec"),False)
        self.engine.action(p["id"],"undo_remove",dict(rev=p["rev"]))
        self.assertEqual(list(self.engine.jobs[p["id"]]["documents"]),["spec"])

    def test_bad_selection_revisions_run_and_copy_failure(self):
        for invalid in [[],None,{"../a":"spec"},{"manual":"invalid"},{"manual":"@saved"},{"manual":[]},{"unknown":"compact"}]:
            with self.subTest(invalid=invalid),self.assertRaises(ValueError):self.create(documents=invalid)
        p=self.create()
        rev=p["rev"]
        with self.assertRaisesRegex(ValueError,"暂停"):self.change(p,{},False)
        self.deliver(p)
        with self.assertRaisesRegex(ValueError,"更新"):
            self.app.request("documents",dict(id=p["id"],rev=rev,documents={}))
        before=self.engine.view(p["id"])["project"]
        with patch("integrations.publish",side_effect=OSError()),self.assertRaises(OSError):self.change(p,{})
        self.assertEqual(before,p)
