"""Opt-in, reproducible checks. Only the desktop can authorize a profile."""
import hashlib, posixpath, re, tempfile, time
from pathlib import Path
import quality, tool_profiles as profiles
from team import require

CPUS=("cortex-m0","cortex-m0plus","cortex-m3","cortex-m4","cortex-m7","cortex-m23","cortex-m33")
LABELS={**profiles.LABELS,"node":"JavaScript 语法","arm":"Arm C 单文件编译","viv":"XSim 行为仿真","multi":"Multisim 原理图与电压仿真"}

def applicable(name,path):
    if name in profiles.RECIPES:return profiles.applicable(name,path)
    path=path.lower()
    if name=="multi":return path.endswith(".cir")
    return (path.startswith("firmware/") and path.endswith(".c") if name=="arm"
            else path.endswith((".js",".mjs",".cjs")) if name=="node" else path.endswith((".v",".sv")))

def policy(p,selected):
    require(isinstance(selected,dict) and set(selected)<=LABELS.keys(),"未知的验收检查")
    import multisim
    if multisim.requested(p) and any(applicable("multi",k) for t in p["nodes"][1:-1] for k in t["paths"]):
        require("multi" in selected,"已选用 Multisim，请确认仿真条件")
    selected=selected.copy()
    for key,value in selected.items():
        if key in profiles.RECIPES:
            eligible=[name for t in p["nodes"][1:-1] for name in t["paths"] if applicable(key,name)]
            choices=eligible if value is True else value
            require(isinstance(choices,list) and 1<=len(choices)<=32 and all(k in eligible for k in choices)
                    and len(set(choices))==len(choices),"请选择本轮对应输入 · "+LABELS[key])
            selected[key]=[name for name in eligible if name in choices]
            continue
        if key=="multi":
            selected[key]=multisim.policy(p,value)
            continue
        require(value in CPUS if key=="arm" else value is True,"请核对验收选项及处理器内核")
        require(any(applicable(key,path) for t in p["nodes"][1:-1] for path in t["paths"]),"本轮没有对应源文件 · "+LABELS[key])
    return selected.copy()

def label(key,setting):
    return LABELS[key]+(" · "+setting if key=="arm" else "")

def verified(p,key,revision=None):
    proof=p.get("validation",{})
    entry=proof.get("evidence",{}).get(key,{})
    if key in profiles.RECIPES:
        selected=p["required_checks"][key]
        results=entry.get("results",[])
        if not isinstance(selected,list) or selected!=[r.get("path") for r in results] or entry.get("count")!=len(results) or any(r.get("exit")!=0 for r in results):return False
    return (entry.get("passed") is True and entry.get("setting")==p["required_checks"][key]
            and entry.get("count",0)>0 and proof.get("revision")== (quality.fingerprint(p) if revision is None else revision))

def prepare(name,files,mapping):
    # Rebuild a closed include tree with generated names. Leave only known compiler headers.
    body=files[name]
    require(safe_c(body),"存在复杂预处理或汇编，请在 IDE 中构建。")
    def directive(m):
        line=m[0]
        if re.fullmatch(r'#\s*(?:define|ifdef|ifndef|if|elif|else|endif|undef|error|warning)\b[^\r\n]*',line):return line
        if re.fullmatch(r'#\s*pragma\s+once\s*',line):return line
        inc=re.fullmatch(r'#\s*include\s*(?:"([\w./-]+)"|<([\w./-]+)>)\s*(?://.*)?',line)
        require(inc,"仅支持明确的头文件名与常用预处理指令。")
        ref=inc[1] or inc[2]
        if inc[2] and ref in ("stdint.h","stdbool.h","stddef.h","limits.h","float.h","stdarg.h","string.h","math.h","assert.h","stdio.h","stdlib.h"):
            return '#include <'+ref+'>'
        path=posixpath.normpath(posixpath.join(posixpath.dirname(name),ref))
        if path not in mapping:
            matches=[p for p in mapping if p.endswith("/"+ref)]
            require(len(matches)==1,"找不到唯一的工程头文件 "+ref+"，请补齐依赖或在 IDE 核对。")
            path=matches[0]
        require(path.endswith((".h",".H")),"只允许引用工程头文件")
        return '#include "' + mapping[path] + '"'
    return re.sub(r'#[^\r\n]*',directive,body)

def safe_c(body):
    return not re.search(r'\\[ \t]*\r?\n|\?\?|%:|\b(?:__asm__|__asm|asm|__has_include(?:_next)?|_Pragma|__pragma)\b',body)

def run(p,tools,token,notify,proof,partial=False):
    from verification import command,issue
    files=quality.files_of(p)
    for key,setting in p.get("required_checks",{}).items():
        if key not in ("node","arm"):continue
        units=[name for name in files if applicable(key,name)]
        if partial and not units:continue
        title=label(key,setting)
        entry=dict(setting=setting,count=0,passed=False,results=[])
        proof.setdefault("evidence",{})[key]=entry
        try:
            require(units,"找不到所选检查的源文件。")
            require(key in tools,"请在软件库中定位 "+("armclang.exe" if key=="arm" else "node.exe")+"，然后重试。")
            require(len(units)<=40,"单轮最多检查 40 个源文件，请拆分工程。")
            notify("正在检查 "+title)
            start=time.monotonic()
            names=units+[k for k in files if k.lower().endswith(".h")] if key=="arm" else units
            mapping={k:"unit"+str(i)+Path(k).suffix.lower() for i,k in enumerate(names)}
            with tempfile.TemporaryDirectory(prefix="Rosette-check-") as root:
                cwd=Path(root)
                for name,short in mapping.items():
                    body=prepare(name,files,mapping) if key=="arm" else files[name]
                    (cwd/short).write_text(body,encoding="utf8",newline="")
                for i,name in enumerate(units):
                    require(time.monotonic()-start<90,"整组检查超时。")
                    short=mapping[name]
                    output=f"object{i}.o"
                    args=(["--target=arm-arm-none-eabi","-mcpu="+setting,"-std=c11","-c",short,"-o",output]
                          if key=="arm" else ["--check",short])
                    code,log=command(Path(tools[key]),args,cwd,token,20)
                    require(not token.is_set(),"已停止")
                    message=log.strip()[:1200].replace(str(cwd),"工程")
                    for path,alias in mapping.items():message=message.replace(alias,path)
                    require(not re.search(r"licen[cs]e (?:error|check|checkout)|failed to check out|unknown target cpu|unsupported option|product definition",message,re.I),
                            "请核对编译器许可、版本与目标内核。")
                    result=dict(path=name,exit=code)
                    if code:
                        reason=message or "工具退出码 "+str(code)
                        proof["issues"].append(issue(p,name,reason,"依据本次工具输出修正源码，保留原功能和测试。"))
                    elif key=="arm":
                        obj=(cwd/output).read_bytes()
                        require(obj.startswith(b"\x7fELF") and len(obj)>52,"没有生成有效的 ELF 目标文件。")
                        result["object_sha256"]=hashlib.sha256(obj).hexdigest()
                    entry["results"].append(result)
                entry.update(count=len(units),passed=all(r["exit"]==0 for r in entry["results"]))
                if entry["passed"]:proof["checks"].append(title+f"通过 · {len(units)} 个文件")
        except (ValueError,OSError) as exc:
            require(not token.is_set(),"已停止")
            entry["error"]=str(exc)[:360]
            proof.setdefault("blocked",title+"未完成 · "+entry["error"])

def simulation(p,proof):
    if not p.get("required_checks",{}).get("viv"):return
    total=len(proof.get("benches",{}))
    passed=sum(s.startswith("XSim 行为仿真通过 · ") for s in proof["checks"])
    ok=total>0 and passed==total and not proof.get("blocked")
    proof.setdefault("evidence",{})["viv"]=dict(setting=True,count=passed,passed=ok)
    if not total and not proof.get("blocked") and not proof["issues"]:
        from verification import issue
        path=next((k for k in quality.files_of(p) if applicable("viv",k)),"")
        proof["issues"].append(issue(p,path,"缺少必检的 Verilog 自检测试台",
            "添加独立的 tb_ 开头模块，成功时输出 PASS，失败输出 FAIL。测试台必须排除在综合之外。"))
    if not ok and not proof["issues"]:
        proof.setdefault("blocked","请配置完整的 XSim 工具，并提供名为 tb_ 开头、成功时输出 PASS 的 Verilog 测试台。")
