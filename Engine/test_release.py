"""Independent acceptance and multi-module release regression tests."""
import copy
import json
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
import assurance,contracts,delivery,engine,environment,quality,runner,team,verification
from test_repair import ok


def project():
    p=engine.draft(dict(goal="串口采集和换算",workspace="",modules=[
        dict(kind="circuit",family="signal",target="source",model="接口"),
        dict(kind="apps",family="cli",target="software",model="采集")]))
    p["nodes"][0]["state"]="done"
    for i,(role,name,body) in enumerate([
        ("hardware","hardware/table.csv","SAMPLE,100,ms"),
        ("software","software/cli.py","SAMPLE='0.1 s'\nprint(int(input())*2)")],1):
        n=team.node("T"+str(i),role,role,"实现","验证",[name],["plan"] if i==1 else ["T1"],"done")
        n.update(module="M"+str(i),result=dict(files=[dict(path=name,content=body)],summary="已提交",risks="",verification="static"))
        p["nodes"].append(n)
    n=team.node("review","review","review","review","review",[],["T2"],"done")
    n["result"]=dict(passed=True,summary="ok",pending="",issues=[])
    p["nodes"].append(n)
    p.update(status="ready",requirements_strict=True,documents={},contract="采集",acceptance="固定输入")
    p["interfaces"]=contracts.interfaces([dict(id="I1",name="SAMPLE",producer="T1",consumer="T2",value="100",unit="ms",
        source=["hardware/table.csv","software/cli.py"])],p["nodes"])
    p["requirements"]=contracts.normalize([dict(id="R1",title="整数倍增",owner="T2",acceptance="x2",method="runtime",
        evidence=["software/cli.py"])],p["nodes"])
    p["cases"]=contracts.cases([dict(requirement="R1",entry="software/cli.py",stdin=str(i),expected=str(i*2),exit=0)
        for i in (1,3)],p["nodes"],p["requirements"])
    return p


def verify(p):
    proof=verification.static(p)
    files=quality.files_of(p)
    contracts.inspect_interfaces(p,files,proof)
    assurance.compare(p,files,threading.Event(),lambda m:None,proof)
    p["validation"]=proof
    return proof


class Gate(unittest.TestCase):
    def test_schema_contracts_reject_extra_properties_and_overflowing_plans(self):
        def walk(d):
            if d["type"]=="object":
                self.assertEqual(set(d["properties"]),set(d["required"]))
                self.assertFalse(d["additionalProperties"])
                for value in d["properties"].values():walk(value)
            if d["type"]=="array":walk(d["items"])
        walk(team.PLAN)
        tasks=[dict(id=f"T{i}",role="software",paths=[f"software/{i}-{j}.py" for j in range(7)],
                    title="软件",brief="实现",check="测试",depends=[]) for i in range(1,19)]
        plan=dict(contract="a",acceptance="b",tasks=tasks)
        original=copy.deepcopy(plan)
        self.assertEqual(len(team.validate_plan(plan,team.WORKERS)[2]),19)
        self.assertEqual(plan,original)

    def test_typed_units_match_equivalent_scales_and_reject_wrong_units(self):
        p=project()
        self.assertTrue(contracts.compare(p,quality.files_of(p))[0]["ok"])
        for value in ("100us","100 μs","100","100 mV"):
            files=quality.files_of(p)
            files["software/cli.py"]=f"SAMPLE='{value}'"
            result=contracts.compare(p,files)[0]
            self.assertFalse(result["ok"])
            self.assertFalse(result["sides"][1]["ok"])
        self.assertEqual(contracts.quantity("5000 mV"),contracts.quantity("5","V"))
        self.assertNotEqual(contracts.quantity("1 mΩ"),contracts.quantity("1 MΩ"))

    def test_named_interface_reader_ignores_unrelated_numbers(self):
        p=project()
        p["nodes"][1]["paths"]=["hardware/a.csv"]
        p["nodes"][2]["paths"]=["software/b.c"]
        files={"a.csv":"RATE,100\nOTHER,1000","b.c":"#define RATE 100\nint timeout=999;"}
        p["nodes"][1]["result"]["files"]=[dict(path="hardware/a.csv",content=files["a.csv"])]
        p["nodes"][2]["result"]["files"]=[dict(path="software/b.c",content=files["b.c"])]
        p["interfaces"]=contracts.interfaces([dict(id="I1",name="RATE",producer="T1",consumer="T2",
            value="100",unit="",source=["hardware/a.csv","software/b.c"])],p["nodes"])
        result=contracts.compare(p,quality.files_of(p))[0]
        self.assertTrue(result["ok"])
        files=quality.files_of(p)
        files["software/b.c"]=files["software/b.c"].replace("RATE 100","RATE 101")
        self.assertFalse(contracts.compare(p,files)[0]["ok"])

    def test_source_config_and_module_edits_invalidate_build_fingerprint(self):
        p=project()
        before=quality.fingerprint(p)
        p["build_settings"]={"part":"A"}
        changed=quality.fingerprint(p)
        self.assertNotEqual(before,changed)
        p["build_settings"]["part"]="B"
        self.assertNotEqual(changed,quality.fingerprint(p))
        p["nodes"][1]["result"]["files"][0]["content"]="SAMPLE,100,us"
        self.assertNotEqual(before,quality.fingerprint(p))

    def test_existing_gowin_or_runtime_target_stays_blocked_without_evidence(self):
        p=project()
        p["modules"]=[dict(kind="fpga",family="gowin",model="GW1NR-9C",target="flash"),
                      dict(kind="mcu",family="stm32",model="STM32F103C8Tx",target="firmware"),
                      dict(kind="apps",family="cli",model="采集",target="software")]
        p["nodes"][1].update(module="M1",role="fpga",paths=["fpga/top.v"])
        p["nodes"][1]["result"]=dict(files=[dict(path="fpga/top.v",content="module top; endmodule")],summary="",risks="",verification="")
        p["nodes"][2].update(module="M2",role="firmware",paths=["firmware/main.c"])
        p["nodes"][2]["result"]=dict(files=[dict(path="firmware/main.c",content="int main(void){return 0;}")],summary="",risks="",verification="")
        p["nodes"][3].update(module="M3",role="software",paths=["software/cli.py"])
        p["nodes"][3]["result"]=dict(files=[dict(path="software/cli.py",content="print('ok')")],summary="",risks="",verification="")
        p["nodes"][-1]["depends"]=["T1","T2","T3"]
        p["validation"]={"evidence":{"arm":{"passed":True},"viv":{"passed":True}}}
        report=quality.inspect(p)
        self.assertFalse(report["can_accept"])
        missing=" ".join(report["missing"])
        self.assertIn(".fs",missing)
        self.assertIn("HEX/BIN",missing)
        self.assertNotIn("cli",missing.lower())

    def test_interfaces_and_negative_runtime_examples_prevent_acceptance(self):
        p=project()
        p["nodes"][2]["result"]["files"][0]["content"]="SAMPLE='999 ms'\nprint(0)"
        p["validation"]=verify(p)
        report=quality.inspect(p)
        self.assertFalse(report["can_accept"])
        self.assertEqual(report["requirements"]["missing"],1)
        self.assertFalse(report["validation"]["interfaces"][0]["ok"] if "validation" in report else p["validation"]["interfaces"][0]["ok"])

    def test_vendor_output_must_be_bound_to_the_current_job_and_real_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();ws=root/"workspace";ws.mkdir()
            p=project()
            p.update(workspace=str(ws),status="ready",delivery_strict=True)
            module=dict(kind="fpga",family="gowin",model="GW1NR-9C",target="flash")
            p["modules"]=[module];p["platform"]="gowin"
            p["nodes"][1].update(module="M1",role="fpga",paths=["fpga/top.v","fpga/pins.cst","fpga/clock.sdc","fpga/design.gprj"])
            files={"fpga/top.v":"module top(input clk,output led); always @(posedge clk) led<=~led; endmodule",
                   "fpga/pins.cst":'IO_LOC "clk" R4;\nIO_LOC "led" T5;',
                   "fpga/clock.sdc":"create_clock -period 10 [get_ports clk]",
                   "fpga/design.gprj":'<Project><Device>GW1NR-9C</Device><File path="top.v"/><File path="pins.cst"/><File path="clock.sdc"/></Project>'}
            p["nodes"][1]["result"]["files"]=[dict(path=k,content=v) for k,v in files.items()]
            fs=ws/"design.fs";fs.write_bytes(b"01"*600+b"\n")
            report=ws/"timing.rpt";report.write_text("All user specified timing constraints are met. Slack (MET) +0.2",encoding="utf8")
            for item in (fs,report):item.touch()
            data=dict(confirmed=True,rev=p["rev"],module="M1",bitstream=str(fs),timing=str(report))
            with self.assertRaises(ValueError):quality.attach(p,dict(data,confirmed=False))
            with self.assertRaises(ValueError):quality.attach(p,dict(data,timing=str(fs)))
            result=quality.attach(p,data)
            p["build"]=result
            self.assertTrue(quality.inspect(p)["modules"][0]["verified"])
            fs.write_bytes(b"00"*600+b"\n")
            with self.assertRaisesRegex(ValueError,"变化"):
                quality.artifact_files(p)

    def test_measurement_and_permission_are_scoped(self):
        p=project()
        assurance.grant(p,"deploy","unit A")
        self.assertFalse(assurance.allowed(p,"deploy","unit B"))
        assurance.grant(p,"runtime")
        self.assertTrue(assurance.allowed(p,"runtime"))
        p["permissions"]["runtime"]["expires"]=1
        self.assertFalse(assurance.allowed(p,"runtime"))
        p["measurements"]={"R1":dict(passed=True,actual="2 V")}
        p["permissions"]["runtime"]["expires"]=9999999999

    def test_budget_blocks_new_model_and_dispatch(self):
        with tempfile.TemporaryDirectory() as d:
            e=engine.Engine(d,managed=True)
            pid=e.create(dict(goal="test",token_budget=15))
            p=e.jobs[pid]
            engine.add_usage(p,p["nodes"][0],runner.TurnUsage.read(
                {"input_tokens":10,"output_tokens":5,"cached_input_tokens":8}))
            self.assertEqual(engine.usage_summary(p)["used"],15)
            e.pump()
            self.assertFalse(e.dispatch(pid,"plan"))
            self.assertEqual(p["status"],"paused")
            e.action(pid,"budget",dict(rev=p["rev"],token_budget=30))
            self.assertFalse(engine.budget_exhausted(p))
            e.close()

    def test_toolchain_and_archive_remain_data_until_explicit_runtime_grant(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            p=project();p["workspace"]=str(root);p["status"]="ready"
            p["validation"]=verify(p)
            app=engine.Engine(root/"db",managed=True)
            app.jobs[p["id"]]=p
            package=root/"project.zip";package.write_bytes(app.bundle(p["id"]))
            external=quality.archive(package)
            self.assertFalse(external["quality"]["can_accept"])
            self.assertFalse(assurance.allowed(external,"runtime"))
            self.assertFalse((root/"software/cli.py").exists())
            app.close()

    def test_two_gowin_modules_need_two_distinct_builds_and_export_both(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);workspace=root/"product";workspace.mkdir()
            data=dict(goal="多个 FPGA 独立构建",workspace=str(workspace),platform="gowin",documents={},
                      modules=[dict(kind="fpga",family="gowin",model="GW1NR-9C",target="flash"),
                               dict(kind="fpga",family="gowin",model="GW2A-LV18PG256C8/I7",target="flash")])
            p=engine.draft(data);p["delivery_strict"]=True;p["status"]="ready"
            p["nodes"][0]["state"]="done"
            def job(index,model):
                folder=f"fpga/{index}/"
                files={folder+"rtl/top.v":"module top(input clk, output led); always @(posedge clk) led <= ~led; endmodule",
                       folder+"pins.cst":'IO_LOC "clk" R4;\nIO_LOC "led" T5;',
                       folder+"timing.sdc":"create_clock -name clk -period 10 [get_ports clk]",
                       folder+"design.gprj":f'<Project><Device>{model}</Device><File path="rtl/top.v"/><File path="pins.cst"/><File path="timing.sdc"/></Project>'}
                task=team.node(f"T{index}","fpga",model,"本机核对","关联位流",list(files),["plan"] if index==1 else ["T1"],"done")
                task["module"]=f"M{index}"
                task["result"]=dict(summary="合规设计",verification="静态",risks="",files=[dict(path=k,content=v) for k,v in files.items()])
                p["nodes"].append(task)
            job(1,"GW1NR-9C")
            job(2,"GW2A-LV18PG256C8/I7")
            review=team.node("review","review","独立复核","","",[],["T2"],"done");review["result"]=dict(summary="复核通过",passed=True,issues=[],pending="")
            p["nodes"].append(review)
            p["rev"]=1
            p["validation"]={"revision":quality.fingerprint(p)}
            self.assertEqual(len(quality.flash_modules(p)),2)
            self.assertEqual(len(quality.pending_builds(p)),2)
            q=quality.inspect(p)
            self.assertEqual(sum("位流 · .fs" in c["label"] for c in q["checks"]),2)
            bit1=workspace/"part1.fs";bit1.write_bytes((b"01"*600)+b"\n")
            timing1=workspace/"part1.rpt";timing1.write_text("All user specified timing constraints are met. Slack (MET) +0.1\n",encoding="utf8")
            age=1710000000000
            for path in (bit1,timing1):
                import os
                os.utime(path,(age/1000,age/1000))
            def attach(module,bit,timing):
                return quality.attach(p,dict(confirmed=True,rev=p["rev"],module=module,bitstream=str(bit),timing=str(timing)))
            p["builds"]={"M1":attach("M1",bit1,timing1)}
            q=quality.inspect(p)
            self.assertTrue(q["modules"][0]["verified"])
            self.assertFalse(q["modules"][1]["verified"])
            self.assertEqual([m["id"] for m in quality.pending_builds(p)],["M2"])
            with self.assertRaisesRegex(ValueError,"同一位流"):
                p["builds"]["M2"]=attach("M2",bit1,timing1)
            bit2=workspace/"part2.fs";bit2.write_bytes((b"10"*600)+b"\n")
            timing2=workspace/"part2.rpt";timing2.write_text("All user specified timing constraints are met. Slack (MET) +0.2\n",encoding="utf8")
            for path in (bit2,timing2):os.utime(path,(age/1000,age/1000))
            p["builds"]["M2"]=attach("M2",bit2,timing2)
            self.assertEqual(quality.pending_builds(p),[])
            self.assertTrue(quality.inspect(p)["can_accept"])
            e=engine.Engine(root/"db");self.addCleanup(e.close);e.jobs[p["id"]]=p
            bundle=e.bundle(p["id"])
            package=workspace/"two-fpga.zip";package.write_bytes(bundle)
            checked=quality.archive(package)
            verdict=next(x for x in checked["quality"]["checks"] if x["label"]=="FPGA 位流与模块配置一致")
            self.assertTrue(verdict["ok"])
            with zipfile.ZipFile(package) as z:
                self.assertIn("build/M1/part1.fs",z.namelist())
                self.assertIn("build/M2/part2.fs",z.namelist())
                self.assertEqual(z.read("build/M2/part2.fs"),bit2.read_bytes())
