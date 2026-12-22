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

    def test_turn_usage_real_stdio_and_no_replay(self):
        self.fake_cli("""
import sys,pathlib,json
sys.stdin.buffer.read()
for _ in range(2):
    print(json.dumps(dict(type='turn.completed',usage=dict(input_tokens=140,cached_input_tokens=120,
          output_tokens=21,reasoning_output_tokens=12))))
pathlib.Path(sys.argv[sys.argv.index('-o')+1]).write_text('{}')
""")
        p=draft(dict(goal="sample"))
        reports=[]
        runner.execute(p,p["nodes"][0],reports.append,threading.Event())
        self.assertEqual(len(reports),1)
        reports[0].add_to(p)
        u=p["token_usage"]
        self.assertEqual((u["input_tokens"],u["output_tokens"],u["cached_input_tokens"],u["reasoning_output_tokens"]),(140,21,120,12))

    def test_turn_usage_missing_legacy_and_bad_counts(self):
        p={}
        for raw in [None,{},dict(output_tokens=7),dict(input_tokens=True,output_tokens=1),
                    dict(input_tokens=-1,output_tokens=1),dict(input_tokens=10**40,output_tokens=3)]:
            runner.TurnUsage.read(raw).add_to(p)
        self.assertEqual(p["token_usage"],dict(legacy=True,missing=6))
        runner.TurnUsage.read(dict(input_tokens=9,output_tokens=0,cached_input_tokens=10)).add_to(p)
        self.assertEqual(p["token_usage"],dict(legacy=True,missing=6,turns=1,input_tokens=9,output_tokens=0))

    def test_project_usage_persists_through_retry_parallel_review_and_consult(self):
        from fixture import simulate
        import time
        app=self.app()
        e=app.engine
        def execute(p,n,notify,stop):
            notify(runner.TurnUsage.read(dict(input_tokens=120,output_tokens=16,cached_input_tokens=50)))
            if n["id"]=="T1" and n["attempt"]==1:return {}
            return simulate(p,n,notify,stop)
        e.execute=execute
        key=e.create(dict(goal="sample"))
        def run(*ids):
            for i in ids:self.assertTrue(e.dispatch(key,i))
            for _ in range(250):
                with e.lock:
                    if not e.active:return
                time.sleep(.01)
            self.fail("worker did not finish")
        run("plan")
        p=e.jobs[key]
        e.action(key,"approve",dict(rev=p["rev"]))
        run("T1")
        run("T1")
        run("T2","T3")
        run("T4")
        run("review")
        self.assertEqual(p["status"],"ready")
        rev=p["rev"]
        answer=app.request("consult",dict(id=key,rev=rev,role="lead",question="test"))
        self.assertEqual(answer["token_usage"]["turns"],8)
        self.assertEqual(rev,p["rev"])
        self.assertEqual(e.view(key)["project"]["token_usage"]["input_tokens"],960)
        app.engine.close()
        app.store.close()
        restored=self.app().request("state?id="+key,{})["project"]
        self.assertEqual(restored["token_usage"]["output_tokens"],128)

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
