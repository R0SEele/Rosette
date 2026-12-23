"""Fixed, non-project Vivado implementation. The HDL author supplies data, never Tcl."""
from pathlib import Path
import hashlib
import zipfile
import json
import re

from adapters import check, save, InputError
from team import require
import verification

EXAMPLE={"part":"xc7a35tcsg324-1","top":"counter","sources":["fpga/counter.v"],"clock":"clk","period_ns":10,
         "ports":[{"name":"clk","pin":"E3","standard":"LVCMOS33"},{"name":"led","pin":"H5","standard":"LVCMOS33"}]}
COUNTER="""module counter(input wire clk, output wire led);
  reg [25:0] count = 0;
  always @(posedge clk) count <= count + 1'b1;
  assign led = count[25];
endmodule
"""

def recipe(body,files):
    try:spec=json.loads(body)
    except ValueError:raise InputError("实现参数须为 JSON") from None
    check(isinstance(spec,dict) and set(spec) in (set(EXAMPLE),set(EXAMPLE)|{"configuration_v"}),"需要 part、top、sources、clock、period_ns 和 ports")
    def name(s):
        return isinstance(s,str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,80}",s)
    part,top=spec["part"],spec["top"]
    check(isinstance(part,str) and re.fullmatch(r"xc[a-z0-9]{5,32}-[a-z0-9-]{1,14}",part),"请给出完整 Vivado 器件型号")
    check(name(top) and name(spec["clock"]),"顶层与主时钟须为简单标识符")
    period=spec["period_ns"]
    check(type(period) in (int,float) and .5<=period<=100000,"请核对主时钟周期（ns）")
    ports=spec["ports"]
    check(isinstance(ports,list) and 2<=len(ports)<=512,"需要完整板级端口定义")
    names=set();pins=set()
    constraints=[]
    for item in ports:
        check(isinstance(item,dict) and set(item)=={"name","pin","standard"},"每个端口需 name、pin 和 standard")
        signal,pin,standard=item["name"],item["pin"],item["standard"]
        check(isinstance(signal,str) and re.fullmatch(r"[a-zA-Z_]\w{0,79}(?:\[\d{1,3}\])?",signal,re.ASCII) and signal not in names,"端口格式错误或重复")
        check(isinstance(pin,str) and re.fullmatch(r"[A-Z]{1,3}[1-9]\d{0,2}",pin) and pin not in pins,"同一管脚多次分配或编号错误")
        check(standard in ("LVCMOS12","LVCMOS15","LVCMOS18","LVCMOS25","LVCMOS33","LVTTL"),"不支持此 IO 电平，请使用原厂 IDE 复核")
        names.add(signal);pins.add(pin)
        constraints.extend([f"set_property PACKAGE_PIN {pin} [get_ports {{{signal}}}]",f"set_property IOSTANDARD {standard} [get_ports {{{signal}}}]"])
    check(spec["clock"] in names,"主时钟没有指定引脚和 IO 电平")
    constraints.append(f"create_clock -period {period} -name sys_clk [get_ports {{{spec['clock']}}}]")
    if "configuration_v" in spec:
        voltage=spec["configuration_v"]
        check(type(voltage) in (int,float) and voltage in (1.5,1.8,2.5,3.3) and part.startswith("xc7"),"须提供与板卡相符的 7 系列配置电压")
        constraints+=["set_property CFGBVS "+("VCCO" if voltage>1.8 else "GND")+" [current_design]",
                      f"set_property CONFIG_VOLTAGE {voltage} [current_design]"]
    sources=spec["sources"]
    check(isinstance(sources,list) and 1<=len(sources)<=80 and all(isinstance(k,str) for k in sources)
          and len(set(sources))==len(sources),"请列出 1 至 80 个设计文件，不含测试台")
    inputs={}
    lines=["set_param general.maxThreads 2"]
    for i,k in enumerate(sources):
        check(k.lower().endswith((".v",".sv")) and k in files and not re.search(r"(?m)^\s*module\s+tb_",files[k]),"找不到独立设计文件 · "+k)
        body=files[k]
        check(verification.check_hdl(body) and not re.search(r"(?i)\b(?:bind|include|incdir)\b",body),"只允许无外部引用的 Verilog 设计")
        filename=f"unit{i}"+Path(k).suffix.lower()
        inputs[filename]=body
        lines.append("read_verilog "+("-sv " if filename.endswith(".sv") else "")+filename)
    lines.extend(["read_xdc board.xdc",f"synth_design -top {top} -part {part}"])
    lines+=['if {[llength [get_ports]] != '+str(len(names))+'} { error "Top-level port coverage mismatch" }',
            'foreach p [get_ports] { if {[get_property PACKAGE_PIN $p] eq "" || [get_property IOSTANDARD $p] eq "DEFAULT"} {error "Missing pin or voltage"} }',
            'if {![llength [get_clocks]]} {error "Clock not created"}',
            'opt_design','place_design','route_design',
            'report_route_status -file routing.rpt','report_drc -file drc.rpt',
            'report_utilization -file utilization.rpt','report_timing_summary -delay_type min_max -report_unconstrained -file timing.rpt',
            'set f [open result.txt w]','puts $f [version -short]',
            'foreach kind {max min} {',
            '  set paths [get_timing_paths -quiet -delay_type $kind -max_paths 1]',
            '  if {![llength $paths]} {error "No timing paths for $kind"}',
            '  set slack [get_property SLACK [lindex $paths 0]]',
            '  if {![string is double -strict $slack] || $slack < 0} {error "Timing violation $kind slack=$slack"}',
            '  puts $f "$kind $slack"','}',
            'close $f','write_bitstream -force design.bit','puts "ROSETTE_IMPLEMENTED"','exit']
    return inputs,"\n".join(constraints)+"\n","\n".join(lines)+"\n",spec

FILES=["tool.log","design.bit","timing.rpt","routing.rpt","utilization.rpt","drc.rpt","result.txt","board.xdc","implement.tcl","inputs.json"]
def run(endpoint,folder,path,body,files,token):
    inputs,xdc,script,spec=recipe(body,files)
    exe=Path(endpoint)/"vivado.bat"
    require(exe.is_file(),"未找到 Vivado 批处理入口")
    for name,source in inputs.items():save(folder/name,source)
    save(folder/"board.xdc",xdc);save(folder/"implement.tcl",script)
    save(folder/"inputs.json",json.dumps(dict(part=spec["part"],top=spec["top"],sources=dict(zip(inputs,spec["sources"]))),ensure_ascii=False,indent=2))
    code,log=verification.command(exe,["-mode","batch","-nojournal","-nolog","-notrace","-source","implement.tcl"],folder,token,1200)
    if re.search(r"(?i)licen[cs]e (?:checkout failed|not found)|no valid licen[cs]e|part .* not found|no parts matched",log):
        raise ValueError("请检查 Vivado 的器件安装和许可")
    err=re.findall(r"(?im)^\s*(?:ERROR|CRITICAL WARNING):[^\r\n]+",log)
    check(code==0 and "ROSETTE_IMPLEMENTED" in log and not err,"实现未通过 · "+(" / ".join(err[-3:]) or log[-500:]))
    return validate(folder,spec,inputs)

def validate(folder,spec,inputs):
    bit=(folder/"design.bit").read_bytes()
    check(len(bit)>8192 and b"\xaa\x99\x55\x66" in bit,"位流格式或同步字异常")
    version,setup,hold=(folder/"result.txt").read_text().strip().splitlines()
    for key,result in (("max",setup),("min",hold)):
        check(result.startswith(key+" ") and float(result.split()[1])>=0,"存在时序违例")
    report=(folder/"timing.rpt").read_text("utf8",errors="replace")
    check("All user specified timing constraints are met" in report and
          all(re.search(r"checking "+k+r"\s*\(0\)",report) for k in ("no_clock","unconstrained_internal_endpoints")),
          "时序未达标或存在未约束的内部时序端点")
    routing=(folder/"routing.rpt").read_text("utf8",errors="replace")
    check(re.search(r"nets with routing errors\.*\s*:\s*0\s*:",routing),"布线错误数量未确认")
    drc=(folder/"drc.rpt").read_text("utf8",errors="replace")
    check("Report DRC" in drc and not re.search(r"(?i)\|\s*(?:Critical Warning|Error)\s*\|",drc),"设计规则检查存在严重问题")
    warnings=re.findall(r"\|\s*([A-Z0-9_-]+)\s*\|\s*Warning\s*\|",drc)
    utilization=(folder/"utilization.rpt").read_text("utf8",errors="replace")
    resources={k:int(n) for k,n in re.findall(r"\|\s*((?:Slice|CLB) (?:LUTs|Registers))\*?\s*\|\s*(\d+)",utilization)}
    check(resources,"未能核实资源使用量")
    warning=" · DRC 提醒 "+"、".join(warnings) if warnings else ""
    if re.search(r"checking no_(?:input|output)_delay\s*\([1-9]",report):warning+=" · 外部 I/O 延迟未约束"
    return dict(summary=f"Vivado {version} · {spec['part']} · 建立 {setup.split()[1]} ns / 保持 {hold.split()[1]} ns · 位流 {len(bit)} 字节"+warning,
                warnings=warnings,resources=resources,files=FILES+list(inputs),passed=True,part=spec["part"],tool_version=version,setup_ns=float(setup.split()[1]),hold_ns=float(hold.split()[1]))

def perform(endpoint,folder,path,body,files,token):
    result=run(Path(endpoint).parent,folder,path,body,files,token)
    sources=json.loads(body)["sources"]
    result["inputs"]={k:hashlib.sha256(files[k].encode()).hexdigest() for k in [path,*sources]}
    with zipfile.ZipFile(folder/"Rebuild.zip","w",zipfile.ZIP_DEFLATED) as z:
        for name in result["files"]:
            if name.endswith((".v",".sv",".tcl",".xdc",".json")):z.write(folder/name,name)
        z.writestr("README.txt","Run in this directory with the specified Vivado version: vivado -mode batch -source implement.tcl\nConfirm the device and all pin and voltage assignments before programming.\n")
    save(folder/"implementation.json",json.dumps(result,ensure_ascii=False,indent=2))
    return result["summary"],FILES+["Rebuild.zip","implementation.json"]
