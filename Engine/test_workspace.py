"""Temporary workspaces and desktop routing. These tests never dispatch real model calls."""
import copy, json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import desktop, domains, integrations, team
from engine import Engine,draft
from test_project import Fixture,seed

class PermanentDelete(Fixture):
    def test_purge_removes_records_keeps_product_and_deliveries(self):
        self.act("approve")
        delivered=Path(self.wait()["delivery"])
        self.act("revise",task="T1",note="重测")
        self.wait()
        self.act("remove_task",task="T4",affected=["T4"])
        self.act("trash")
        d=self.e.root/self.k
        self.assertTrue(list(d.glob("before-delete-*.json")))
        self.assertTrue(list(d.glob("revision-*.json")))
        t=self.e.view()["trash"][0]
        self.app.request("action",dict(op="purge",id=self.k,rev=t["rev"],confirmed=True))
        self.assertFalse(d.exists())
        self.assertFalse(Engine(self.e.root).view()["trash"])
        self.assertTrue((delivered/"qa/4.txt").is_file())
        self.assertTrue((self.ws/".agents/skills/rf-stm32/SKILL.md").is_file())
    def test_confirmation_stale_revision_and_restored_protection(self):
        with self.assertRaises(ValueError):self.e.action(self.k,"purge",dict(rev=0,confirmed=True))
        self.act("trash")
        row=self.e.view()["trash"][0]
        for body in [dict(rev=row["rev"]),dict(rev=-1,confirmed=True),dict(confirmed=True)]:
            with self.assertRaises(ValueError):self.e.action(self.k,"purge",body)
        self.e.action(self.k,"restore",row)
        with self.assertRaises(ValueError):self.e.action(self.k,"purge",dict(row,confirmed=True))
        self.assertTrue((self.e.root/self.k/"project.json").exists())
    def test_unrecognized_files_and_external_change_block_purge(self):
        self.act("trash")
        row=self.e.view()["trash"][0]
        d=self.e.root/self.k
        unknown=d/"user.txt"
        unknown.write_text("preserve")
        with self.assertRaises(ValueError):self.e.purge([row])
        self.assertTrue(unknown.exists())
        unknown.unlink()
        f=d/"project.json"
        obj=json.loads(f.read_text("utf8"));obj["rev"]+=1
        f.write_text(json.dumps(obj),"utf8")
        with self.assertRaises(ValueError):self.e.purge([row])
        self.assertTrue(f.exists())
    def test_empty_bin_preflight_and_other_projects(self):
        self.act("trash")
        self.second=seed(self.ws)
        self.e.jobs[self.second["id"]]=self.second
        self.e.save(self.second)
        third=seed(self.ws)
        self.e.jobs[third["id"]]=third
        self.e.save(third)
        clear=lambda items:self.app.request("empty_trash",dict(confirmed=True,items=items))
        stale=self.e.view()["trash"]
        self.e.action(self.second["id"],"trash",dict(rev=0))
        rows=self.e.view()["trash"]
        for invalid in [stale,[rows[0],rows[0]],[rows[0],dict(rows[1],rev=99)]]:
            with self.assertRaises(ValueError):clear(invalid)
            self.assertTrue((self.e.root/self.k/"project.json").exists())
        with self.assertRaises(ValueError):self.app.request("empty_trash",dict(items=rows))
        self.assertEqual(clear(rows),dict(count=2))
        reread=Engine(self.e.root).view()
        self.assertEqual(reread["trash"],[])
        self.assertEqual(reread["project"]["id"],third["id"])

class ProjectDomains(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name)
        self.product=self.base/"演示"
        self.product.mkdir()
        self.tools={k:dict(t,path="simulated") for k,t in integrations.catalog.items()}
        self.triple=[dict(kind="mcu",family="stm32",model="STM32F407VGT6"),
                     dict(kind="fpga",family="amd7",model="XC7A35T"),
                     dict(kind="soc",family="rk",model="RK3588")]
    def test_valid_categories_and_no_hardware_in_software(self):
        self.assertNotIn("stm32",domains.TYPES)
        self.assertIn("stm32",domains.TYPES["mcu"]["options"])
        self.assertIn("amd7",domains.TYPES["fpga"]["options"])
        self.assertTrue(domains.fits(self.tools["viv"],"fpga"))
        self.assertFalse(domains.fits(self.tools["viv"],"cyclone"))
        self.assertTrue(domains.fits(self.tools["quartus"],"cyclone"))
        self.assertFalse(domains.fits(self.tools["mx"],"desktop"))
        self.assertTrue(domains.fits(self.tools["vscode"],"desktop"))
        self.assertTrue(domains.fits(self.tools["ren"],"rl78"))
        self.assertTrue(domains.fits(self.tools["sw"],"assembly"))
        custom=dict(id="local",roles=["fpga"],platforms=["fpga"],path=str(self.base/"unknown.exe"))
        tools=integrations.discover({"local":custom,"viv":dict(custom,id="viv")})
        self.assertIn("cyclone",tools["local"]["matches"])
        self.assertIn("amd7",tools["viv"]["matches"])
        self.assertNotIn("cyclone",tools["viv"]["matches"])
        self.assertNotIn("stm32",tools["local"]["matches"])
        self.assertIn("assembly",tools["sw"]["matches"])
        self.assertIn("desktop",tools["vscode"]["matches"])
        for t in self.tools.values():
            self.assertTrue(set(t["platforms"])<=set(domains.FAMILIES))
    def test_invalid_module_combinations(self):
        for invalid in [[],[dict(kind="fpga",family="stm32")],[dict(kind="mcu",family="amd7")],
                        [dict(kind="general",family="other"),*self.triple],self.triple*2]:
            with self.assertRaises(ValueError):domains.normalize(dict(modules=invalid))
    def test_compatibility_without_mutating_legacy(self):
        legacy=dict(platform="rk",secondary=["stm32","fpga"],board="RK3588")
        original=copy.deepcopy(legacy)
        cfg=domains.modules_for(legacy)
        self.assertEqual([m["kind"] for m in cfg],["soc","mcu","fpga"])
        self.assertEqual(legacy,original)
    def test_defaults_and_workspace_roundtrip(self):
        with patch("desktop.runner.version",return_value="test"),patch("desktop.it.discover",return_value=self.tools):
            app=desktop.Desktop(self.base/"data")
            self.assertEqual(app.info()["modules"],[dict(kind="general",family="other",model="")])
            app.request("workspace",dict(root=str(self.product),modules=self.triple))
            app.engine.close()
            reload=desktop.Desktop(self.base/"data")
            self.assertEqual(reload.info()["modules"],self.triple)
            reload.engine.close()
    def test_creation_snapshot_and_architect_context(self):
        with patch("desktop.runner.version",return_value="test"),patch("desktop.it.discover",return_value=self.tools):
            app=desktop.Desktop(self.base/"data")
        self.addCleanup(app.engine.close)
        with patch.object(app.engine,"pump"):
            pid=app.request("create",dict(workspace=str(self.product),goal="设计接口",mode="auto",modules=self.triple))["id"]
        p=app.engine.jobs[pid]
        self.assertEqual(p["modules"],self.triple)
        self.assertEqual(p["secondary"],["amd7","rk"])
        prompt=team.prompt(p,p["nodes"][0])[0]
        for key in ("STM32F407VGT6","XC7A35T","RK3588","engineering_modules"):
            self.assertIn(key,prompt)
        names={t["name"] for items in p["tools"].values() for t in items}
        self.assertIn("AMD Vivado",names)
        self.assertIn("STM32CubeMX",names)
        self.assertIn("Windows OpenSSH",names)
        self.assertNotIn("Intel Quartus",names)
        self.assertNotIn("瑞萨 e² studio / FSP",names)
        self.assertEqual(Engine(app.engine.root).view()["project"]["modules"],self.triple)

if __name__=="__main__":unittest.main()
