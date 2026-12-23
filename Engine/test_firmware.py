"""Real compiler fixtures, multi-file projects and startup-vector audits."""
import binascii
import json
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
import adapters,firmware,engine,integrations,quality,team,workbench
from test_repair import ok

def record(address,kind,payload=b""):
    body=bytes([len(payload)])+address.to_bytes(2,"big")+bytes([kind])+payload
    return b":"+binascii.hexlify(body+bytes([-sum(body)%256])).upper()

def valid_hex():
    data=(0x20005000).to_bytes(4,"little")+(0x08000021).to_bytes(4,"little")+bytes(range(8,256))
    rows=[record(0,4,b"\x08\x00")]
    for offset in range(0,len(data),16):rows.append(record(offset,0,data[offset:offset+16]))
    rows.extend([record(0,5,b"\x08\x00\x00\x21"),b":00000001FF",b""])
    return b"\n".join(rows)

def valid_map():
    return """Image Entry point : 0x08000021
Load Region LR_IROM1 (Base: 0x08000000, Size: 0x00000100, Max: 0x00010000, ABSOLUTE)
Execution Region ER_IROM1 (Exec base: 0x08000000, Load base: 0x08000000, Size: 0x00000100, Max: 0x00010000, ABSOLUTE)
Execution Region RW_IRAM1 (Exec base: 0x20000000, Load base: 0x08000100, Size: 0x00000100, Max: 0x00005000, ABSOLUTE)
__Vectors 0x08000000 Data
Reset_Handler 0x08000021 Thumb Code
"""

class Firmware(unittest.TestCase):
    def test_keil_adapter_delivers_axf_in_the_declared_manifest_order(self):
        source='{"part":"STM32F103C8Tx","app":"void app_init(void){} void app_loop(void){}"}'
        with tempfile.TemporaryDirectory() as tmp:
            # The workbench passes a canonical directory, even with an 8.3 TEMP path.
            root=Path(tmp).resolve(strict=True)
            def cube(mx,folder,part,name,**kwargs):
                board=folder/"Board"
                (board/"MDK-ARM").mkdir(parents=True)
                (board/"Core/Src").mkdir(parents=True)
                project=board/"MDK-ARM/Board.uvprojx"
                project.write_text("<Project/>",encoding="utf8")
                (board/"Board.ioc").write_text("generated",encoding="utf8")
                main=board/"Core/Src/main.c"
                main.write_text("int main(void){}",encoding="utf8")
                return project
            def build(uv,project,folder,part,token):
                for name,body in (("Board.axf",b"axf"),("Board.hex",valid_hex()),
                                  ("Board.bin",b"bin"),("Board.map",valid_map().encode()),
                                  ("build.log",b"0 Error(s)")):
                    (folder/name).write_bytes(body)
                return firmware.image(valid_hex(),valid_map(),part)[1]
            def inspect(data,project):
                data["_board"]={"part":data["part"]}
                return root/"Board/Core/Src/main.c"
            with patch("adapters.it.cube",side_effect=cube), \
                 patch("firmware.inspect_generated",side_effect=inspect), \
                 patch("firmware.integrate"), patch("firmware.build",side_effect=build), \
                 patch("firmware.rebuild",return_value=True):
                _,outputs=adapters.board("keil",("uv","mx"),root,source,{},threading.Event())
            self.assertEqual(outputs,workbench.OUTPUTS["keil"].split())
            self.assertIn("Board.axf",outputs)
            with zipfile.ZipFile(root/"Board.zip") as archive:
                self.assertIn("Board/MDK-ARM/Board.uvprojx",archive.namelist())

    def test_hex_startup_map_and_f103_memory_are_cross_checked(self):
        binary,info=firmware.image(valid_hex(),valid_map(),"STM32F103C8Tx")
        self.assertEqual(info["flash_bytes"],256)
        self.assertEqual(info["flash_capacity"],65536)
        self.assertEqual(info["ram_capacity"],20480)
        self.assertEqual(info["msp"],"0x20005000")
        self.assertEqual(binary,(0x20005000).to_bytes(4,"little")+(0x08000021).to_bytes(4,"little")+bytes(range(8,256)))
        for bad_hex,bad_map in [
            (valid_hex().replace(b":00000001FF",b""),valid_map()),
            (valid_hex(),valid_map().replace("0x08000021 Thumb","0x08000201 Thumb")),
            (valid_hex(),valid_map().replace("0x00005000","0x00000800")),
            (valid_hex(),valid_map().replace("0x08000000 Data","0x08000004 Data")),
        ]:
            with self.assertRaises(ValueError):firmware.image(bad_hex,bad_map,"STM32F103C8Tx")

    def test_base_and_rtos_routes_require_owned_inputs(self):
        hw="hardware/pins.csv"
        files={hw:"PA9,USART1_TX\nPA10,USART1_RX\n"}
        base=dict(part="STM32F103C8Tx",pins={"PA9":"USART1_TX","PA10":"USART1_RX"},basis=hw,
                  baud=115200,clock_hz=8000000,rtos="bare",app="void app_init(void){} void app_loop(void){}")
        result=firmware.parse_spec(json.dumps(base),files)
        self.assertEqual(result["_commands"],["set mode USART1 Asynchronous",
            "set ip parameters USART1 BaudRate 115200","set pin PA9 USART1_TX","set pin PA10 USART1_RX"])
        base["rtos"]="cmsis_v2"
        with self.assertRaisesRegex(ValueError,"已验证的自动固件路线为裸机.*CMSIS-RTOS v2"):
            firmware.parse_spec(json.dumps(base),files)
        for changes in [
            {"pins":{"PA9":"USART1_TX","PA10":"USART1_RX","PA13":"GPIO_Output"}},
            {"basis":"hardware/missing.csv"},
            {"pins":{"PA9":"USART1_TX","PA10":"USART1_RX","PB0":"ADC1_IN0"}},
            {"clock_hz":72000000},
            {"rtos":"unsupported"},
            {"app":None},
        ]:
            candidate=dict(base,**changes)
            with self.assertRaises(ValueError):firmware.parse_spec(json.dumps(candidate),files)
        self.assertEqual(firmware.parse_spec('{"part":"STM32F103C8Tx"}',{},True)["_commands"],[])

    def test_multi_file_closed_include_tree(self):
        data={"part":"STM32F103C8Tx","sources":["firmware/App.c","firmware/App.h"],
              "rtos":"bare"}
        files={**data,"sources":data["sources"]}
        files={data["sources"][0]:'#include "App.h"\nstatic unsigned tick;\nvoid app_init(void){tick=0;}\nvoid app_loop(void){tick++;}',
               data["sources"][1]:"#ifndef APP_H\n#define APP_H\nextern unsigned tick;\n#endif\n"}
        plan=firmware.parse_spec(json.dumps(data),files)
        self.assertEqual(list(plan["_app"]),["unit0.c","unit1.h"])
        self.assertIn('#include "unit1.h"',plan["_app"]["unit0.c"])
        with self.assertRaises(ValueError):
            firmware.parse_spec(json.dumps(dict(data,sources=["other/missing.c"])),files)

    def test_success_receipt_is_bound_to_source_and_archive(self):
        source='{"part":"STM32F103C8Tx","app":"void app_init(void){} void app_loop(void){}"}'
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);ws=root/"product";ws.mkdir()
            p=engine.draft(dict(goal="基线固件",workspace=str(ws),modules=[dict(kind="mcu",family="stm32",model="STM32F103C8Tx",target="firmware")]))
            p["nodes"][0]["state"]="done"
            n=team.node("T1","firmware","F103","基线工程","构建",["firmware/board.mdk.json"],["plan"],"done")
            n.update(module="M1",result=dict(summary="ok",risks="",verification="",files=[dict(path="firmware/board.mdk.json",content=source)]))
            review=team.node("review","review","审查","","",[],["T1"],"done");review["result"]=ok()
            p["nodes"] += [n,review]
            endpoint=("uv","mx")
            output=workbench.OUTPUTS["keil"].split()
            info=dict(part="STM32F103C8Tx",flash_bytes=2048,flash_capacity=65536,ram_bytes=1024,
                      ram_capacity=20480,vectors="0x08000000",msp="0x20005000",reset="0x08000021",
                      entry="0x08000021",bin_bytes=2048,sha256="a"*64,reproducible=True,board={},sources={})
            calls=[]
            def run(key,*args):
                folder=ws/"ToolRuns"/key/("20261223-140000-"+f"{len(calls):06x}")
                folder.mkdir(parents=True,exist_ok=True)
                calls.append(folder)
                package=folder/"project.zip"
                with zipfile.ZipFile(package,"w") as archive:archive.writestr("Board/source.c","int x;")
                outputs={"Board.zip":package.read_bytes(), "Board.hex":valid_hex(),"build.log":b"0 Error(s)\n",
                         "Board.bin":bytes(256),"Board.axf":b"a"*100,"Board.map":valid_map().encode(),
                         "memory.json":json.dumps(info).encode(),"rebuild.log":b"0 Error(s)\n"}
                for name in output:(folder/name).write_bytes(outputs[name])
                for name in workbench.names("keil"):
                    if not (folder/name).exists():(folder/name).write_text('{"path":"firmware/board.mdk.json","tool":"keil","exit":0}',encoding="utf8")
                return dict(path=args[2],source_sha256=workbench.sha(source.encode()),mode="后台执行",
                    tool="keil",firmware=info,summary="示例",exit=0,
                    hashes={name:workbench.sha((folder/name).read_bytes()) for name in workbench.names("keil")},
                    folder=folder.relative_to(ws).as_posix())
            with patch("workbench.run",side_effect=run):
                proof=__import__("verification").static(p)
                p["required_checks"]={"keil":["firmware/board.mdk.json"]}
                workbench.verify(p,{"keil":endpoint},threading.Event(),lambda _:None,proof)
            p.update(validation=dict(proof,revision=quality.fingerprint(p)),status="ready")
            self.assertTrue(quality.inspect(p)["can_accept"])
            self.assertEqual(len(quality.artifact_files(p)),len(workbench.names("keil")))
