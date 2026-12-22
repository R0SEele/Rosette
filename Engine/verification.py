"""Bounded, project-wide checks. Adapters get local tool paths only from the desktop."""
import json, posixpath, re, subprocess, tempfile, time
from pathlib import Path
from xml.etree import ElementTree as ET
import quality, repair, runner
from team import require

def local_tools(tools):
    result={}
    for key,entry,names in (("viv","vivado.bat",("xvlog.bat","xelab.bat","xsim.bat")),
                            ("gowin","gw_ide.exe",("gw_sh.exe",))):
        exe=Path(tools.get(key,{}).get("path",""))
        if exe.name.lower()!=entry or not exe.is_file() or not exe.is_absolute():continue
        if all((exe.parent/name).is_file() for name in names):result[key]=str(exe.parent)
    return result

def issue(p,path,why,fix):
    return dict(task=repair.owner(p,path),reason=(path+" · "+why)[:1000],fix=fix[:1500])

def static(p):
    files=quality.files_of(p)
    issues=[]
    counts={}
    for name,body in files.items():
        ext=Path(name).suffix.lower()
        try:
            if ext==".py":compile(body,name,"exec",dont_inherit=True)
            elif ext==".json":json.loads(body)
            elif ext in (".html",".htm"):
                for ref in re.findall(r'<(?:script|link|img)\b[^>]*?\b(?:src|href)\s*=\s*["\']([^"\']+)["\']',body,re.I):
                    rel=ref.split("?")[0].split("#")[0]
                    if not rel or ":" in rel or rel.startswith("/") or "{" in rel or "$" in rel:continue
                    if posixpath.normpath(posixpath.join(posixpath.dirname(name),rel)) not in files:
                        issues.append(issue(p,name,"找不到引用的资源 "+rel,"核对实际交付目录及相对路径。必要时补充对应文件。"))
            else:continue
            counts[ext]=counts.get(ext,0)+1
        except (SyntaxError,ValueError,OverflowError,RecursionError) as err:
            issues.append(issue(p,name,str(err),"修复语法或数据格式，并检查调用方。"))
    checks=["本机静态检查 · "+"、".join(k+" × "+str(v) for k,v in counts.items())] if counts else []
    return dict(checks=checks,issues=issues[:20],revision=quality.fingerprint(p))

def command(exe,args,cwd,token,timeout=180):
    """Fixed executables, generated ASCII basenames and no user command strings."""
    require(exe.name in {"xvlog.bat","xelab.bat","xsim.bat","gw_sh.exe"} and exe.is_file(),"请重新检测工程工具")
    require(not re.search(r'[&|<>^%!"\r\n]',str(exe)) and all(re.fullmatch(r"[-A-Za-z0-9_./]+",s) for s in args),"工具目录或参数不适用于自动验证")
    require(not token.is_set(),"已停止")
    output=cwd/"tool.log"
    with output.open("wb") as stream:
        proc=subprocess.Popen([str(exe),*args],cwd=cwd,stdin=subprocess.DEVNULL,stdout=stream,
                              stderr=subprocess.STDOUT,creationflags=runner.HIDDEN)
        try:
            start=time.monotonic()
            while proc.poll() is None:
                require(not token.wait(.15),"已停止")
                require(time.monotonic()-start<timeout and output.stat().st_size<8000000,"验证超时或日志过长")
        finally:runner.stop_process(proc)
    log=output.read_bytes()[:8000000].decode("utf8","replace")
    return proc.returncode,log

def check_hdl(body):
    # No includes, system I/O, foreign interfaces or preprocessor indirection.
    return (not re.search(r'(?i)(?:DPI-|\\\r?\n|\b(?:import|export)\b)',body) and
            not re.search(r'\$(?!(?:display|finish|fatal|error|warning|time|signed|unsigned|clog2|random|urandom|realtime|itor|rtoi)\b)',body)
            and not re.search(r'\x60(?!(?:timescale|default_nettype|resetall)\b)',body))

def failure(code,log,tb=""):
    bad=re.search(r"(?im)^\s*(?:FAIL(?:ED|URE)?|ERROR|FATAL|ASSERTION FAILED)\b[^\n]*",log)
    if bad:return bad.group(0).strip()[:800]
    if code:return "工具返回 "+str(code)+" · "+log.strip()[-500:]
    if tb and not re.search(r"(?im)^\s*PASS(?:\s+|$)",log):return tb+" 未输出明确 PASS"
    return ""

def simulate(p,tools,token,notify,proof):
    files={k:v for k,v in quality.files_of(p).items() if k.lower().endswith(".v")}
    benches=[(k,t) for k,v in files.items() for t in re.findall(r"(?m)^\s*module\s+(tb_\w{1,72})\b",v,re.ASCII)]
    prior=p.get("repair",{}).get("benches",{})
    now={tb:path for path,tb in benches}
    for tb,path in prior.items():
        if tb not in now:
            proof["issues"].append(issue(p,path,"缺少原测试台 "+tb,"恢复原自检模块和失败断言，修复设计后重新运行。"))
    proof["benches"]={**prior,**now}
    if not benches:return
    if "viv" not in tools:
        proof["checks"].append("未运行行为仿真 · 未启用 XSim")
        return
    if len(benches)>8 or any(not check_hdl(body) for body in files.values()):
        proof["blocked"]="自动仿真仅支持不含外部调用和文件读写的独立 Verilog 测试台，需核对仿真环境。"
        return
    bindir=Path(tools["viv"])
    notify("正在运行整套 Verilog 行为仿真")
    with tempfile.TemporaryDirectory(prefix="rosette-rtl-") as d:
        cwd=Path(d)
        names={}
        for i,(path,body) in enumerate(files.items()):
            short=f"unit{i}.v"
            names[short]=path
            (cwd/short).write_text(body,encoding="utf8",newline="")
        def run(tool,args,default="",tb=""):
            code,log=command(bindir/tool,args,cwd,token)
            message=failure(code,log,tb)
            if not message:return True
            key=next((k for k in names if k in message),None)
            path=names.get(key,default)
            if key:message=message.replace(key,path)
            if re.search(r"(?i)\blicen[cs]e\b|environment variable|access is denied",message):
                proof["blocked"]="请检查 XSim 许可和安装目录。"
            else:
                proof["issues"].append(issue(p,path,message,"检查完整设计及测试台。修复根因，保留失败断言和原验收标准，成功时单独输出 PASS。"))
            return False
        if not run("xvlog.bat",list(names)):return
        for i,(path,tb) in enumerate(benches):
            name=f"sim_{i}"
            if run("xelab.bat",[tb,"-s",name,"-timescale","1ns/1ps"],path) and run("xsim.bat",[name,"-runall"],path,tb):
                proof["checks"].append("XSim 行为仿真通过 · "+tb)
            if proof.get("blocked"):return

def native_recipe(p):
    """Reconstruct only the supported, declarative subset. Never source project scripts."""
    files=quality.files_of(p)
    projects=[(k,v) for k,v in files.items() if k.lower().endswith(".gprj") and quality.check_project(k,v,files)]
    require(len(projects)==1,"请在高云 IDE 中核对多工程构建范围。")
    name,xml=projects[0]
    root=ET.fromstring(xml)
    device=root.findtext("Device").strip()
    require(re.fullmatch(r"GW[A-Za-z0-9_-]{6,80}(?:/[A-Za-z0-9_-]{1,16})?",device),"请核对完整的器件型号。")
    part=root.find("Device").get("name","").strip()
    require(not part or re.fullmatch(r"GW[A-Za-z0-9_-]{2,80}",part),"请核对器件系列标识。")
    lines=["set_device "+("-name "+part+" " if part else "")+device]
    inputs={}
    for item in root.iter("File"):
        if item.get("enable","1").lower() in ("false","0"):continue
        key=posixpath.normpath(posixpath.join(posixpath.dirname(name),item.get("path","").replace("\\","/")))
        ext=Path(key).suffix.lower()
        body=files[key]
        require(ext in (".v",".sv",".cst",".sdc"),"此工程包含需使用高云 IDE 核对的 IP 或其他输入。")
        if ext in (".v",".sv"):require(check_hdl(body),"此工程的 HDL 需要在高云 IDE 内构建。")
        else:
            for line in body.splitlines():
                if not line.strip() or line.lstrip().startswith(("#","//")):continue
                if ext==".cst":
                    valid=re.fullmatch(r'\s*IO_(?:LOC|PORT)\s+"[A-Za-z0-9_]+(?:\[\d+\])?"\s+[A-Za-z0-9_., =-]+;\s*',line)
                else:
                    valid=re.fullmatch(r'\s*create_clock\s+(?:-name\s+\w+\s+)?-period\s+\d+(?:\.\d+)?\s+\[get_ports\s+(?:\{\w+\}|\w+)\]\s*;?\s*',line,re.ASCII)
                require(valid,"此工程含复杂约束，请使用高云 IDE 构建并关联结果。")
        short="src"+str(len(inputs))+ext
        inputs[short]=(key,body)
        kind={".v":"verilog",".sv":"systemverilog",".cst":"cst",".sdc":"sdc"}[ext]
        lines.append("add_file -type "+kind+" "+short)
    lines.append("run all")
    return inputs,"\n".join(lines)+"\n"

def build(p,tools,token,notify,proof):
    if "gowin" not in tools:
        proof["blocked"]="请配置高云 FPGA Designer，或关联本轮位流与时序报告。"
        return
    from integrations import newdir
    inputs,script=native_recipe(p)
    notify("正在进行高云综合、布局布线与位流生成")
    folder=newdir(p["workspace"],"ToolRuns/Gowin")
    for name,(_,body) in inputs.items():(folder/name).write_text(body,encoding="utf8",newline="")
    (folder/"build.tcl").write_text(script,encoding="ascii")
    code,log=command(Path(tools["gowin"])/"gw_sh.exe",["build.tcl"],folder,token,1800)
    problem=failure(code,log)
    if problem:
        if re.search(r"licen[cs]e|not supported|not found.*device|permission denied",problem,re.I):
            proof["blocked"]="请核对高云工具许可和器件支持后继续。"
        else:
            key=next((k for k in inputs if k in problem),None)
            path=inputs[key][0] if key else ""
            proof["issues"].append(issue(p,path,problem.replace(key,path) if key else problem,"核对本轮综合和布局布线错误，修复设计或约束。不得修改验收条件。"))
        return
    fs=list(folder.rglob("*.fs"))
    timing=[f for f in folder.rglob("*") if f.name.lower().endswith((".tr.html",".tr.txt",".tr.rpt"))]
    if len(fs)!=1 or not timing:
        proof["blocked"]="请核对高云工具输出，关联本轮位流与时序报告。"
        return
    report=timing[0].read_bytes()[:4000000].decode("utf8","replace")
    if quality.negative_timing(report):
        proof["issues"].append(issue(p,"","本轮高云时序报告存在违例","检查时钟、关键路径和流水级，不得放宽目标时钟规避问题。"))
        return
    proof["candidate"]=dict(bitstream=str(fs[0]),timing=str(timing[0]))
    proof["checks"].append("高云工具已生成位流与报告，时序待核对")
    proof["blocked"]="位流与报告已生成，请核对器件和时序。"
