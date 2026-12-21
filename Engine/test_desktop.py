"""Offline desktop acceptance tests. No user data, Codex work or physical devices."""
import json, socket, tempfile, time, threading, unittest, zipfile
from pathlib import Path
from unittest.mock import patch
import team, devices, integrations as it, desktop
from engine import draft, Engine
from test_engine import response

class Workspace(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.temp=Path(d.name)
        self.product=self.temp/"产品 A"
        self.product.mkdir()

    def test_workspace_scope(self):
        self.assertEqual(it.workspace(str(self.product)),self.product.resolve())
        for directory in (it.ROOT,it.ROOT/"web",Path(self.product.anchor),self.temp/"absent"):
            with self.assertRaises(ValueError):it.workspace(str(directory))
        for file in (self.product,self.temp/"other",self.product/"a"/".."/".."/"x.txt"):
            with self.assertRaises(ValueError):it.inside(self.product,file)

    def test_binary_types(self):
        for name in ("A.SLDPRT","b.ms14","123/设计.epro2","output.axf","component.PcbDoc","assembly.SLDASM"):
            with self.assertRaises(ValueError):team.safe_path(name)
        self.assertEqual(team.safe_path("机械/outline.dxf"),"机械/outline.dxf")

    def test_versions(self):
        p=draft(dict(goal="交付",workspace=str(self.product),platform="rk",secondary=["stm32"]))
        rel="hardware/信号表.csv"
        p["nodes"]+=[dict(role="hardware",paths=[rel],result=dict(files=[dict(path=rel,content="GND")])),dict(role="review",paths=[],result=dict(passed=True))]
        a=Path(it.publish(p))
        p["nodes"][1]["result"]["files"][0]["content"]="TX"
        b=Path(it.publish(p))
        self.assertNotEqual(a,b)
        self.assertEqual((a/rel).read_text("utf8"),"GND")
        self.assertEqual((b/rel).read_text("utf8"),"TX")
        self.assertEqual(json.loads((b/".rosette-report.json").read_text("utf8"))["secondary"],["stm32"])

    def test_manual_coverage(self):
        e=Engine(self.temp/"desk",response)
        self.addCleanup(e.close)
        k=e.create(dict(mode="manual",roles=["software","firmware"],goal="demo",workspace=str(self.product)))
        for _ in range(150):
            if e.view(k)["project"]["status"]!="planning":break
            time.sleep(.02)
        p=e.view(k)["project"]
        self.assertEqual(p["status"],"failed")
        self.assertIn("指定岗位",p["nodes"][0]["error"])
        self.assertEqual(len(p["nodes"]),1)

    def test_roles_and_platforms(self):
        tools={k:dict(t,path="simulated") for k,t in it.catalog.items()}
        def names(p,secondary):
            return {r:[t["name"] for t in s] for r,s in desktop.snapshot(tools,p,secondary).items()}
        rk=names("rk",[])
        combined=names("rk",["stm32"])
        self.assertIn("Windows OpenSSH",rk["robot"])
        self.assertNotIn("STM32CubeMX",rk["firmware"])
        self.assertIn("STM32CubeMX",combined["firmware"])
        self.assertIn("Keil µVision 5",combined["firmware"])
        self.assertIn("瑞萨 e² studio / FSP",names("ra",[])["firmware"])
        self.assertNotIn("瑞萨 e² studio / FSP",combined["firmware"])
        self.assertIn("SOLIDWORKS",combined["mechanical"])
        self.assertIn("嘉立创 EDA 专业版",combined["hardware"])
        self.assertNotIn("SOLIDWORKS",combined["hardware"])

    def test_generate_and_inspect(self):
        eda=Path(it.make_eda(self.product,"UART_TX\nUART_RX\nGND").splitlines()[-1])
        self.assertIn("EDA 图元数 6",it.read_file(eda))
        self.assertIn("UART_TX",it.read_file(eda))
        with self.assertRaises(ValueError):it.make_eda(self.product,"invalid~signal")
        dxf=Path(it.make_dxf(self.product,80,60,3.2,5).splitlines()[-1])
        self.assertEqual(it.read_file(dxf).count("CIRCLE"),4)
        self.assertEqual(it.read_file(dxf).splitlines().count("LINE"),4)
        with self.assertRaises(ValueError):it.make_dxf(self.product,80,60,12,5)
        archive=self.product/"archive.epro2"
        with zipfile.ZipFile(archive,"w") as z:z.writestr("data/demo.txt","dummy")
        self.assertIn("data/demo.txt",it.read_file(archive))
        self.assertFalse((self.product/"data").exists())

    def test_no_external_keil_actions(self):
        f=self.product/"test.uvprojx"
        f.write_text("<root><BeforeMake><RunUserProg1>1</RunUserProg1><UserProg1Name>not-run</UserProg1Name></BeforeMake></root>","utf8")
        with patch("integrations.subprocess.run") as run:
            with self.assertRaisesRegex(ValueError,"外部构建"):it.build_keil(str(f),f,self.product)
            run.assert_not_called()

    def test_pro_sheet_and_index(self):
        from eda_pro import write_signals,check_index
        index,page=write_signals(self.product,["UART_TX","UART_RX","GND"])
        self.assertNotIn(b"\r",page.read_bytes())
        self.assertIn("1 个原理图页",it.read_file(index))
        self.assertIn("UART_TX、UART_RX、GND",it.read_file(page))
        with self.assertRaises(ValueError):check_index(index,page,["GND"])
        with self.assertRaises(FileExistsError):write_signals(self.product,["GND"])

    def test_eda_inner_failure_is_not_success(self):
        with patch("eda_pro.validate",return_value=({"ok":True,"value":{"ok":False,"summary":{"error":1}}},0)):
            with self.assertRaisesRegex(ValueError,"未确认格式通过"):
                it.make_eda(self.product,"TX","mock")

    def test_per_product_registry(self):
        with patch("desktop.runner.version",return_value="test"),patch("desktop.it.discover",return_value={}),patch("devices.inventory",return_value=[USB]):
            d=desktop.Desktop(self.temp/"settings")
            record=dict(add=True,root=str(self.product),name="底盘",kind="usb",key=USB["key"],platform="stm32")
            bound=d.request("devices",record)["devices"][0]
            self.assertEqual(bound["state"],"present")
            with self.assertRaisesRegex(ValueError,"已绑定"):d.request("devices",record)
            self.assertFalse(d.request("devices",{"root":str(self.temp)})["devices"])
            second=desktop.Desktop(self.temp/"settings")
            self.assertEqual(second.request("devices",{"root":str(self.product).upper()})["devices"][0]["id"],bound["id"])
            self.assertFalse(second.request("devices",dict(root=str(self.product),remove=bound["id"]))["devices"])

USB=dict(key="probe/123",label="ST-Link",port="COM7",model="test",known=True)
class Connections(unittest.TestCase):
    def test_unplug_and_reconnect(self):
        m=devices.Monitor()
        item=dict(kind="usb",id="board",key=USB["key"],name="STM32")
        with patch("devices.inventory",side_effect=[[USB],[],[dict(USB,key="probe/999")],[dict(USB,port="COM12")],OSError()]):
            seen=[m.status([item])["devices"][0] for _ in range(5)]
        self.assertEqual([x["state"] for x in seen],["present","missing","missing","present","unknown"])
        self.assertEqual(seen[3]["port"],"COM12")

    def test_ssh_input(self):
        r=dict(user="robot",host="rk-board.local",port="22",name="main")
        self.assertEqual(devices.ssh_record(r)["port"],22)
        for override in (dict(host="192.168.1.0/24"),dict(host="-x"),dict(port=65536),dict(host="user@192.0.2.1"),dict(user="a b"),dict(host="192.0.2.1:22"),dict(host="a;b")):
            with self.assertRaises(ValueError):devices.ssh_record({**r,**override})

    def test_loopback_service_and_loss(self):
        for data,expected in [(b"SSH-2.0-test\r\n","reachable"),(b"not SSH\r\n","unknown")]:
            with socket.socket() as sock:
                sock.bind(("127.0.0.1",0))
                sock.listen(1)
                sock.settimeout(4)
                def respond():
                    with sock.accept()[0] as c:
                        c.sendall(data[:2])
                        c.sendall(data[2:])
                th=threading.Thread(target=respond)
                th.start()
                dest=dict(host="127.0.0.1",port=sock.getsockname()[1])
                self.assertEqual(devices.probe(dest),expected)
                th.join()
        self.assertEqual(devices.probe(dest),"offline")

    def test_login_state_lifetime(self):
        d=dict(id="demo",kind="ssh")
        m=devices.Monitor()
        with patch("devices.inventory",return_value=[]),patch("devices.ssh",return_value="Linux aarch64\nuptime"):
            m.verify(d)
            def state():return m.status([d])["devices"][0]["state"]
            self.assertEqual(state(),"verified")
            m.cache["demo"]=(time.time(),"reachable",time.time()-46,"old")
            self.assertEqual(state(),"reachable")
            m.verify(d)
            with patch("devices.probe",return_value="offline"):m.check(d)
            self.assertEqual(state(),"offline")
            with patch("devices.probe",return_value="reachable"):m.check(d)
            self.assertEqual(state(),"reachable")

if __name__=="__main__":unittest.main()
