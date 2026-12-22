"""Model selection contracts. No account, external service, or real inference."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from desktop import Desktop
from engine import draft
import runner


class Models(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.product=self.root/"product"
        self.product.mkdir()
        env=patch.dict(os.environ,CODEX_HOME=str(self.root))
        env.start()
        self.addCleanup(env.stop)

    def app(self):
        with patch("desktop.runner.version",return_value="test"),patch("desktop.it.discover",return_value={}):
            app=Desktop(self.root/"data",managed=True)
        self.addCleanup(app.store.close)
        self.addCleanup(app.engine.close)
        return app

    def test_project_snapshots_default_and_role_settings(self):
        app=self.app()
        self.assertEqual(app.info()["codex_model"],"")
        app.request("default_model",dict(codex_model="team-v2"))
        def create(**data):
            args=dict(workspace=str(self.product),mode="auto",goal="make a product",
                      modules=[dict(kind="general",family="other")],**data)
            return app.request("create",args)["id"]
        a=create(role_models=dict(lead="planner",firmware="provider/board:3",review="critic"))
        b=create(codex_model="")
        app.request("default_model",dict(codex_model="team-v3"))
        app.engine.close()
        app.store.close()
        again=self.app()
        self.assertEqual(again.info()["codex_model"],"team-v3")
        p=again.engine.jobs[a]
        for role,model in [("lead","planner"),("hardware","team-v2"),("firmware","provider/board:3"),("review","critic")]:
            self.assertEqual(runner.task_model(p,dict(role=role)),model)
        self.assertEqual(again.engine.jobs[b]["codex_model"],"")
        self.assertEqual(runner.task_model({},dict(role="lead")),"")

    def test_model_edits_check_revision_state_and_settings(self):
        app=self.app()
        key=app.engine.create(dict(goal="test"))
        p=app.engine.jobs[key]
        data=dict(id=key,op="models",rev=p["rev"],codex_model="other",role_models=dict(lead="boss"))
        for status in ("planning","working","stopping","done"):
            p["status"]=status
            with self.assertRaises(ValueError):app.request("action",data)
        p["status"]="paused"
        with self.assertRaises(ValueError):app.request("action",dict(data,role_models={"ghost":"test"}))
        with self.assertRaises(ValueError):app.request("action",dict(data,role_models={"lead":"--unsafe"}))
        self.assertEqual(p["codex_model"],"")
        app.request("action",data)
        self.assertEqual(runner.task_model(p,p["nodes"][0]),"boss")
        with self.assertRaisesRegex(ValueError,"更新"):app.request("action",data)
        app.request("action",dict(data,rev=p["rev"],role_models=dict(lead="")))
        self.assertEqual(runner.task_model(p,p["nodes"][0]),"other")

    def test_invalid_ids_never_reach_cli(self):
        for value in [False,1,None,[],{}, "-m","--model=other","model extra","a\n","a"*129,"id&echo","中文"]:
            with self.subTest(value=value),self.assertRaises(ValueError):
                draft(dict(goal="test",codex_model=value))
            with self.subTest(value=value),self.assertRaises(ValueError):
                draft(dict(goal="test",role_models={"review":value}))

    def test_failed_save_does_not_change_live_settings(self):
        app=self.app()
        with patch.object(app,"save",side_effect=OSError()),self.assertRaises(OSError):
            app.request("default_model",dict(codex_model="unsaved"))
        self.assertEqual(app.info()["codex_model"],"")
        key=app.engine.create(dict(goal="test",codex_model="initial"))
        app.engine.action(key,"stop",{})
        old=app.engine.view(key)["project"]
        with patch.object(app.store,"save",side_effect=OSError()),self.assertRaises(OSError):
            app.request("action",dict(id=key,op="models",rev=old["rev"],codex_model="new",role_models={}))
        self.assertEqual(app.engine.view(key)["project"],old)

    def fake_cli(self,program):
        # Substitute a local process for Codex while keeping real stdio and cleanup.
        original=subprocess.Popen
        self.commands=[]
        def start(cmd,**kwargs):
            self.commands.append(cmd)
            return original([sys.executable,"-I","-B","-u","-c",program,*cmd[1:]],**kwargs)
        self.enterContext(patch("runner.cli",return_value="test-codex"))
        self.enterContext(patch("runner.subprocess.Popen",side_effect=start))

    def test_exec_with_and_without_override(self):
        self.fake_cli("""
import sys,pathlib
assert sys.stdin.buffer.read()
pathlib.Path(sys.argv[sys.argv.index('-o')+1]).write_text('{}')
""")
        for settings,model in [({},""),({"codex_model":"shared"},"shared"),
                               ({"codex_model":"shared","role_models":{"lead":"my/agent:small"}},"my/agent:small")]:
            p=draft(dict(goal="sample",**settings))
            runner.execute(p,p["nodes"][0],lambda msg:None,threading.Event())
            command=self.commands[-1]
            self.assertIn("multi_agent",command)
            self.assertIn("shell_tool",command)
            self.assertEqual(command[command.index("-s")+1],"read-only")
            self.assertEqual(command.count("--model"),int(bool(model)))
            if model:
                i=command.index("exec")+1
                self.assertEqual(command[i:i+2],["--model",model])
                self.assertNotIn('model_reasoning_effort="medium"',command)
            else:self.assertIn('model_reasoning_effort="medium"',command)

    def test_model_with_effort_and_attachments_reaches_child_then_cleans_up(self):
        self.fake_cli("""
import sys,pathlib
body=sys.stdin.buffer.read()
files=[sys.argv[i+1] for i,x in enumerate(sys.argv) if x=='--image']
assert [pathlib.Path(p).read_bytes() for p in files]==[b'abc',b'def']
assert 'model_reasoning_effort="high"' in sys.argv
assert b"data:image/" not in body
pathlib.Path(sys.argv[sys.argv.index('-o')+1]).write_text('{}')
""")
        p=draft(dict(goal="sample",codex_model="model",effort="medium",role_efforts=dict(lead="high")))
        p["_images"]=[b"abc",b"def"]
        runner.execute(p,p["nodes"][0],lambda msg:None,threading.Event())
        cmd=self.commands[-1]
        self.assertFalse(Path(cmd[cmd.index("--image")+1]).exists())
        for info in [dict(images=False),dict(efforts=["low"])]:
            with patch("runner._capabilities",{"model":info}),self.assertRaises(ValueError):
                runner.execute(p,p["nodes"][0],lambda msg:None,threading.Event())
        self.assertEqual(len(self.commands),1)

    def test_unavailable_model_is_not_retried_on_default(self):
        self.fake_cli("""import sys; sys.stdin.buffer.read(); sys.exit(1)""")
        p=draft(dict(goal="sample",codex_model="unknown-model"))
        with self.assertRaisesRegex(ValueError,"所选模型"):
            runner.execute(p,p["nodes"][0],lambda msg:None,threading.Event())
        self.assertEqual(len(self.commands),1)

    def test_model_list_handshake_filter_and_next_page(self):
        self.fake_cli("""
import json
assert json.loads(input())['method']=='initialize'
print(json.dumps(dict(id=1,result={})))
assert json.loads(input())['method']=='initialized'
print(json.dumps(dict(method='notice')))
first=json.loads(input())
assert first['method']=='model/list' and first['params']['includeHidden'] is False
print(json.dumps(dict(id=2,result=dict(nextCursor='next',data=[
    dict(model='a',id='alias'),dict(model='b',hidden=True),dict(model='--bad')]))))
assert json.loads(input())['params']['cursor']=='next'
print(json.dumps(dict(id=3,result=dict(data=[dict(model='a'),dict(id='second')]))))
""")
        self.assertEqual(runner.list_models(),["a","second"])
        self.assertNotIn("exec",self.commands[0])

    def test_model_list_timeout_closes_input(self):
        self.fake_cli("import sys; sys.stdin.buffer.read()")
        with self.assertRaisesRegex(ValueError,"超时"):runner.list_models(.15)

    def test_list_failure_keeps_default_and_hides_raw_error(self):
        app=self.app()
        app.request("default_model",dict(codex_model="selected"))
        with patch("runner.list_models",side_effect=OSError("internal diagnostics")):
            response=app.request("models",{})
        self.assertEqual(response["models"],[])
        self.assertNotIn("internal",response["error"])
        self.assertEqual(app.info()["codex_model"],"selected")
