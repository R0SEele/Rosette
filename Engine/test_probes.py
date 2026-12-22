import tempfile,threading,unittest
from pathlib import Path
from unittest.mock import patch
import probes,verification,quality

def sample(files):
    return dict(collaboration=True,nodes=[{},dict(id="T1",role="firmware",paths=list(files),
                result=dict(files=[dict(path=k,content=v) for k,v in files.items()])),{}])

class Probes(unittest.TestCase):
    def test_require_exact_profile_and_applicable_source(self):
        p=sample({"firmware/main.c":"int x;"})
        for item in ({"node":True},{"arm":"m3 -v"},{"clang":True},{"viv":"false"}):
            with self.assertRaises(ValueError):probes.policy(p,item)
        self.assertEqual(probes.policy(p,{"arm":"cortex-m7"}),{"arm":"cortex-m7"})
    def test_fixed_args_and_object_required(self):
        p=sample({"firmware/main.c":'#include "inc/b.h"\nint x;', "firmware/inc/b.h":"#pragma once"})
        p["required_checks"]={"arm":"cortex-m4"}
        proof=verification.static(p)
        with patch("verification.command",return_value=(0,"")) as call:
            probes.run(p,{"arm":"armclang.exe"},threading.Event(),lambda _:None,proof)
        self.assertIn("-mcpu=cortex-m4",call.call_args.args[1])
        self.assertIn("blocked",proof)
        self.assertFalse(proof["evidence"]["arm"]["passed"])
    def test_no_external_source_or_macro_includes(self):
        for body in ('#include "C:/file.h"','#include "../outside.h"','#include X','#include_next "foo.h"',
                     '#pragma comment(lib,"foo")','%:include "test.h"','#in\\\nclude "file"'):
            with self.assertRaises(ValueError):probes.prepare("main.c",{"main.c":body},{})
    def test_keil_fallback_and_executable_names(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            uv=root/"UV4"/"UV4.exe"
            cc=root/"ARM"/"ARMCLANG"/"bin"/"armclang.exe"
            for f in (uv,cc):
                f.parent.mkdir(parents=True)
                f.touch()
            self.assertEqual(verification.local_tools(dict(keil=dict(path=str(uv)),node=dict(path=str(uv)))),{"arm":str(cc)})
    def test_required_simulation_needs_a_passing_testbench(self):
        p=sample({"fpga/top.v":"module top;endmodule"})
        p["required_checks"]={"viv":True}
        for benches in ({},{"tb_test":"fpga/top.v"}):
            proof=dict(verification.static(p),benches=benches)
            probes.simulation(p,proof)
            self.assertFalse(proof["evidence"]["viv"]["passed"])
            if benches:self.assertTrue(proof.get("blocked"))
            else:self.assertEqual(proof["issues"][0]["task"],"T1")
    def test_eda_and_cad_metadata(self):
        p=sample({"a.ewp":"<project><configuration><name>Test</name></configuration><file><name>$PROJ_DIR$/main.c</name></file></project>",
                  "a.xpr":'<Project><FileSet><File Path="$PPRDIR/top.v"/></FileSet></Project>',
                  "a.qsf":"set_global_assignment -name DEVICE abc\nset_global_assignment -name VERILOG_FILE top.v",
                  "a.dxf":"0\nSECTION\n2\nENTITIES\n0\nENDSEC\n0\nEOF\n","a.kicad_sch":"(kicad_sch (version 20230121))"})
        self.assertEqual(len(verification.static(p)["issues"]),3)
        p["nodes"][1]["result"]["files"].extend([dict(path="main.c",content="int x;"),dict(path="top.v",content="module top;endmodule")])
        self.assertFalse(verification.static(p)["issues"])
