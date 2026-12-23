"""Offline regression checks. These do not connect to COM or run CLI agents."""
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import engine, integrations, multisim, multisim_worker, probes, quality, shared, team, verification
from test_repair import ok

SOURCE = "* Divider\nV1 vin 0 DC 5\nR1 vin vout 1k\nR2 vout 0 1k\n.end"
PATH = "simulation/divider.cir"
TEST = dict(command="op",node="vout",metric="last",low="2.49",high="2.51")


def bridge(req, token, notify, folder):
    (folder/"circuit.ms14").write_bytes(b"MSMCompressedElectronicsWorkbenchXML-test")
    (folder/"circuit.cir").write_text(req["body"])
    (folder/"data.csv").write_text("V(vout)\n2.5\n")
    (folder/"result.raw").write_bytes(b"test")
    (folder/"run.log").write_text("test")
    (folder/"circuit.layout-validation.json").write_text("{}")
    return dict(version="test",pins=6,count=1,native_report=False)


class Multisim(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ws = Path(tmp.name).resolve()
        self.token = threading.Event()
        self.p = p = engine.draft(dict(goal="仿真",workspace=str(self.ws),documents={}))
        p["nodes"].extend([team.node("T1","simulation","仿真","分压","输出 Multisim[op|vout|last|2.49|2.51]",[PATH],["plan"]),
                           team.node("review","review","审查","","",[],["T1"])])
        p["nodes"][1].update(result=dict(summary="分压",risks="",verification="待测",files=[dict(path=PATH,content=SOURCE)]))
        p["nodes"][-1].update(result=ok())
        p["required_checks"] = probes.policy(p,dict(multi={PATH:TEST}))
        p["status"] = "ready"

    def verify(self):
        proof = verification.static(self.p)
        multisim.verify(self.p,dict(multi="multisim.exe"),self.token,lambda _:None,proof)
        self.p["validation"] = proof
        return proof

    def test_only_bounded_analyses(self):
        self.assertEqual(multisim.proposal(self.p["nodes"][1]),TEST)
        for cmd in ("op\nquit","tran 1n 90","dc v1 1 2 -1","dc v1 0 5 0.00001","op; write x","source x"):
            with self.assertRaises(ValueError):
                multisim.profile(dict(TEST,command=cmd))
        for data in (True,{},{"bad.cir":TEST},{PATH:dict(TEST,low="nan")},{PATH:dict(TEST,high="2")}):
            with self.assertRaises(ValueError):
                probes.policy(self.p,{"multi":data})
        for cmd in ("tran 1u 1m","dc V1 0 5 0.1","op"):
            self.assertEqual(multisim.profile(dict(TEST,command=cmd))["command"],cmd.lower())

    def test_netlist_does_not_admit_scripts_or_files(self):
        for command in (".include foo",".load secret",".control","R4 vin 0 1k ; exec","V2 vin 0 PULSE(1 2 3 4 5 6 $a)",
                        "R3 vin 0 1e500","C1 vin 0 -1","R1 vin 0 1k","R9 vin x 1k"):
            with self.assertRaises(ValueError):
                multisim.parse(SOURCE.replace(".end",command+"\n.end"),TEST)
        with self.assertRaises(ValueError):multisim.parse(SOURCE,dict(TEST,node="missing"))
        body,n=multisim.parse(SOURCE.replace("* Divider","* 中文注释"),TEST)
        self.assertEqual(n,3)
        self.assertTrue(body.isascii())

    def test_pin_recheck_detects_modified_connection(self):
        path=self.ws/"test.xml"
        xml="""<root><Item Class="CiComponent" CiID="1"><CiComponent LocalName="&amp;ASCR1"/></Item>"""
        for pin in ("1","2"):
            xml+=f"""<Item Class="CiPort" CiID="p{pin}"><CiPort Component="1" LocalName="&amp;ASC{pin}"><Nodes><Item CiID="n{pin}"/></Nodes></CiPort></Item>
                <Item Class="CiNode" CiID="n{pin}"><CiNode LocalName="&amp;ASCv{pin}"><Ports><Item CiID="p{pin}"/></Ports></CiNode></Item>"""
        path.write_text(xml+"</root>")
        self.assertEqual(multisim_worker.check_pins(path,[["R1","v1","v2"]]),2)
        with self.assertRaises(ValueError):multisim_worker.check_pins(path,[["R1","v1","v3"]])

    def test_drop_nonfinite_or_incomplete_samples(self):
        path=self.ws/"data.csv"
        for data in ("V(vout)\nNaN","V(vout)\ninf","V(vout)\n2\n3","V(vin)\n5"):
            path.write_text(data)
            with self.assertRaises(ValueError):multisim.measure(path,1,TEST)
        path.write_text("v1,V(vout)\n0,0\n5,2.5\n")
        self.assertEqual(multisim.measure(path,2,dict(TEST,command="dc v1 0 5 5",metric="pp"))["value"],2.5)
        with self.assertRaises(ValueError):multisim.measure(path,2,dict(TEST,command="dc v1 0 5 1"))
        with self.assertRaises(ValueError):multisim.measure(path,2,dict(TEST,command="tran 1 6"))

    @patch("multisim.bridge",side_effect=bridge)
    def test_missing_or_tampered_artifacts_never_pass(self,_):
        self.assertFalse(quality.inspect(self.p)["can_accept"])
        proof=self.verify()
        self.assertTrue(quality.inspect(self.p)["can_accept"])
        root=Path(integrations.publish(self.p))
        self.assertTrue((root/"Multisim/01/circuit.ms14").is_file())
        app=engine.Engine(self.ws/"db")
        app.jobs[self.p["id"]]=self.p
        package=self.ws/"test.zip"
        package.write_bytes(app.bundle(self.p["id"]))
        with zipfile.ZipFile(package) as z:
            self.assertEqual(z.read("Multisim/01/data.csv").decode().splitlines()[1],"2.5")
        archive=quality.archive(package)
        self.assertEqual(archive["_files"][PATH],SOURCE)
        self.assertTrue(archive["quality"]["checks"][-1]["ok"])
        bad=self.ws/"incomplete.zip"
        with zipfile.ZipFile(package) as src,zipfile.ZipFile(bad,"w") as dst:
            for name in src.namelist():
                if not name.endswith(".ms14"):dst.writestr(name,src.read(name))
        self.assertFalse(quality.archive(bad)["quality"]["checks"][-1]["ok"])
        unit=proof["evidence"]["multi"]["results"][0]
        (self.ws/unit["folder"]/"data.csv").write_text("V(vout)\n1\n")
        with self.assertRaises(ValueError):app.action(self.p["id"],"accept",dict(rev=self.p["rev"]))
        with self.assertRaises(ValueError):app.bundle(self.p["id"])
        self.assertEqual(self.p["status"],"ready")

    @patch("multisim.bridge",side_effect=bridge)
    def test_mismatch_sent_to_owner_even_if_review_passed(self,_):
        self.p["required_checks"]["multi"][PATH]=dict(TEST,high="2",low="1")
        app=engine.Engine(self.ws/"db",lambda *args:ok(),managed=True)
        app.tool_provider=lambda:{"multi":"multisim.exe"}
        node=self.p["nodes"][-1]
        result=app.integrate(self.p,node,lambda _:None,self.token)
        self.assertFalse(result[0]["passed"])
        self.assertEqual(result[0]["issues"][0]["task"],"T1")
        app.save(self.p)
        app.finish_review(self.p,node,result)
        self.assertEqual(self.p["status"],"working")
        self.assertIn("2.5 V",self.p["nodes"][1]["review_notes"][0]["reason"])

    @patch("multisim.bridge",side_effect=bridge)
    def test_session_authorization_and_budget(self,worker):
        task=self.p["nodes"][1]
        shared.snapshot(self.p)
        desk=shared.Copy(self.p,task,self.ws,lambda _:None,lambda _:None,self.token,{"multi":"multisim.exe"})
        desk.call("rosette_write",dict(path=PATH,offset=0,remove=0,content=SOURCE))
        for _ in range(2):self.assertIn("2.5 V",desk.check("multisim")["checks"][-1])
        with self.assertRaises(ValueError):desk.check("multisim")
        desk.circuits=0
        self.p["required_checks"].clear()
        with self.assertRaises(ValueError):desk.check("multisim")
        self.assertEqual(worker.call_count,2)

    def test_missing_software_blocks_without_requesting_rewrites(self):
        proof=verification.static(self.p)
        multisim.verify(self.p,{},self.token,lambda _:None,proof)
        self.assertIn("Multisim",proof["blocked"])
        self.assertFalse(proof["issues"])
        self.token.set()
        with self.assertRaises(ValueError):self.verify()

    @patch("multisim.bridge",side_effect=bridge)
    def test_changed_source_invalidates_measurement(self,_):
        self.verify()
        self.p["nodes"][1]["result"]["files"][0]["content"]=SOURCE.replace("1k","2k")
        self.assertFalse(quality.inspect(self.p)["can_accept"])
        with self.assertRaises(ValueError):quality.artifact_files(self.p)
