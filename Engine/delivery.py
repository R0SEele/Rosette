"""Per-module release policy. Files from model tasks never count as a build."""
import hashlib
import json
import re
from pathlib import Path
import domains
from team import require, text

TARGETS={"source":"源码与文档","native":"高云原生工程","flash":"高云工程与 .fs 位流",
         "firmware":"完整固件与烧录文件","fpga":"FPGA 实现与位流","pcb":"PCB 制造资料",
         "cad":"可编辑模型与回读","simulation":"仿真与测量结果","deployable":"部署包与健康检查",
         "software":"可运行软件与测试"}
DEFAULT={"apps":"software","mcu":"firmware","fpga":"fpga","cad":"cad","sim":"simulation",
         "soc":"deployable","robotics":"deployable","circuit":"pcb","general":"source"}
EXTRA={"robotics":["software","simulation"],"soc":["software","firmware"],"circuit":["simulation"],
       "apps":["deployable"],"fpga":["simulation"],"mcu":["simulation"]}
INPUTS={
 "firmware":(".mdk.json",".arduino.json",".c",".cpp",".ino",".s",".rs",".uvprojx",".ewp"),
 "fpga":(".v",".sv",".vhd",".vhdl",".td.json",".quartus.json",".vivado.json"),
 "pcb":(".kicad_pcb",".pcbdoc",".epcb2",".pcb",".brd",".pcb.json"),
 "cad":(".plate.json",".assembly.json",".step",".stp",".scad",".fcstd",".sldprt",".sldasm",".py"),
 "simulation":(".cir",".ms14",".m",".slx",".py",".spice",".sweep.json",".v",".sv"),
 "deployable":(".service",".py",".js",".cs",".cpp",".c",".yaml",".yml",".xml","dockerfile"),
 "software":(".py",".js",".mjs",".cjs",".ts",".cs",".cpp",".c",".rs",".html",".java",".go"),
}
NEEDS={"firmware":"完整编译链接与有效 HEX/BIN","fpga":"器件约束、布局布线、时序和位流",
       "pcb":"原理图、PCB、ERC/DRC、Gerber、钻孔、贴片坐标与 BOM","cad":"可编辑模型和几何回读",
       "simulation":"可重复运行的仿真与测量判据","deployable":"部署包、目标身份和健康检查",
       "software":"独立目录运行与固定用例测试"}
# Artifact groups for hand-reviewed vendor outputs. Every group is compulsory.
SETS={
 "firmware":[(".hex",".bin"),(".map",),(".log",".txt"),(".zip",)],
 "fpga":[(".bit",".sof",".pof",".rbf",".svf",".bin"),(".rpt",".txt",".html"),(".log",)],
 "pcb":[(".kicad_sch",".schdoc",".esch2"),(".kicad_pcb",".pcbdoc",".epcb2"),(".gbr",".gbl",".gtl"),(".drl",".xln"),
        ("bom.csv","bom.xlsx"),(".pos","positions.csv","pickplace.csv"),("erc.rpt","erc.txt"),("drc.rpt","drc.txt")],
 "cad":[(".sldprt",".sldasm",".fcstd",".ipt",".f3d"),(".step",".stp"),(".rpt",".txt",".log")],
 "simulation":[(".cir",".ms14",".slx",".m",".asc",".pdsprj"),(".csv",".raw",".vcd"),(".log",".rpt",".txt")],
 "deployable":[(".zip",".tar.gz",".deb",".whl"),("health.log","health.txt"),("target.json",)],
 "software":[(".zip",".whl",".msix",".jar"),("tests.log","tests.txt","tests.xml"),("startup.log","startup.txt")],
}

def options(m):
    if m["kind"]=="general":return ["source"]
    if m["family"]=="gowin":return ["flash","native","source"]
    return [DEFAULT[m["kind"]],*EXTRA.get(m["kind"],[]),"source"]

def validate_target(module,target):
    require(target=="auto" or target in options(module),"交付目标与工程类型不匹配，请逐模块选择")
    return options(module)[0] if target=="auto" else target

def scopes(p):
    modules=domains.modules_for(p)
    result=[]
    explicit=any("target" in m for m in modules)
    global_target=p.get("target","auto")
    for i,m in enumerate(modules,1):
        if explicit:
            level=validate_target(m,m.get("target","auto"))
        elif m["family"]=="gowin":
            level=global_target if global_target in ("source","native","flash") else "flash"
        elif global_target in options(m) or len(modules)==1 and global_target in TARGETS:
            level=global_target
        else:level="source"
        result.append(dict(id=f"M{i}",name=m.get("model") or domains.FAMILIES[m["family"]],kind=m["kind"],
                           family=m["family"],target=level,label=TARGETS[level]))
    return result

def validate_modules(p,tasks):
    modules=scopes(p)
    ids={s["id"] for s in modules}
    for t in tasks:
        if not t.get("paths"):continue
        if not t.get("module"):
            candidates=[s for s in modules if t["role"] in domains.TYPES[s["kind"]]["roles"]]
            if len(candidates)==1:t["module"]=candidates[0]["id"]
            elif len(modules)==1:t["module"]="M1"
        require(not t.get("module") or t["module"] in ids,"任务引用了未定义的工程模块")
    if any("target" in m for m in p.get("modules",[])):
        for s in modules:
            require(any(t.get("module")==s["id"] and t["paths"] for t in tasks),s["id"]+" 缺少专业负责人")

def sha(data):
    return hashlib.sha256(data).hexdigest()

def signature(p,files):
    config={k:p.get(k) for k in ("modules","board","platform","secondary","target","required_checks","requirements",
                                "interfaces","cases","build_settings","toolchain","run_tools","contract","acceptance")}
    config["tasks"]=[{k:n.get(k) for k in ("id","role","paths","module","depends","check")} for n in p.get("nodes",[]) if n.get("paths")]
    config["files"]={k:sha(v.encode()) for k,v in files.items() if isinstance(v,str)}
    return sha(json.dumps(config,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode())

def owners(p,s):
    nodes=[n for n in p.get("nodes",[]) if n.get("paths")]
    if any(t.get("module") for t in nodes):return [n for n in nodes if n.get("module")==s["id"]]
    if len(scopes(p))==1:return nodes
    return [n for n in nodes if n["role"] in domains.TYPES[s["kind"]]["roles"]]

def scope_files(p,s,files):
    tasks=owners(p,s)
    return {k:files[k] for t in tasks for k in t["paths"] if k in files and files[k]}

def has_output(p,s,files,revision):
    level=s["target"]
    proof=p.get("validation",{})
    manual=p.get("vendor_outputs",{}).get(s["id"],{})
    own=scope_files(p,s,files)
    if manual and manual.get("revision")==revision and manual.get("target")==level:
        return "人工核对 · "+manual["tool"]+" "+manual["version"]
    if proof.get("revision")!=revision:return ""
    if level=="software":
        tests=[t for t in proof.get("runtime",[]) if t["case"]["entry"] in files]
        cases=[c for c in p.get("cases",[]) if c["entry"] in files]
        if len(cases)>=2 and [t["case"] for t in tests]==cases and all(t["passed"] for t in tests):
            return f"独立目录通过 {len(tests)} 项测试"
    if level=="simulation" and proof.get("sweeps") and any(r["path"] in files and r["passed"] for r in proof["sweeps"]):
        return "计算仿真 · 已核对多工况及限值"
    if level=="cad" and any(r["path"] in files and r["passed"] for r in proof.get("assemblies",[])):
        return "参数化模型 · 几何及间隙检查"
    if level=="deployable" and p.get("deployment",{}).get("revision")==revision and p["deployment"].get("healthy") and p["deployment"].get("module")==s["id"]:
        return "目标主机健康检查通过"
    if level=="fpga":
        entry=proof.get("evidence",{}).get("vivimpl",{})
        expected=p.get("required_checks",{}).get("vivimpl",[])
        results=entry.get("results",[])
        intended=re.search(r"XC[A-Z0-9]{5,32}-[A-Z0-9-]{1,14}",s["name"].upper())
        if (entry.get("setting")==expected and entry.get("passed") is True and
            [r.get("path") for r in results]==[x for x in expected if x in own] and
            results and len(results)==len([x for x in expected if x in own]) and
            all(r.get("exit")==0 and r.get("implementation",{}).get("passed") is True for r in results)):
            imported=results[0].get("implementation",{})
            digests={k:hashlib.sha256(v.encode()).hexdigest() for k,v in own.items() if isinstance(v,str)}
            if (all(imported.get("inputs",{}).get(k)==v for k,v in digests.items() if k in imported.get("inputs",{})) and
                (not intended or imported.get("part","").upper()==intended[0])):
                return imported.get("summary","Vivado 综合、实现和位流生成通过")
        if any(r.get("path") in own and r.get("passed") and r.get("part") for r in proof.get("implementations",[])):
            return "完整实现 · 时序、资源与位流"
    if level=="pcb" and any(r["path"] in files and r["passed"] for r in proof.get("fabrication",[])):
        return "ERC、DRC 及制板资料已核对"
    accepted={"firmware":{"keil":{"Board.hex","Board.zip","build.log","Board.bin","Board.axf","memory.json","Board.map","rebuild.log"},"ard":{"Sketch.hex"}},
              "cad":{"sw":{"plate.SLDPRT"},"fc":{"plate.FCStd","plate.step"}},
              "simulation":{"multi":set()}}
    import probes
    for tool,required in accepted.get(level,{}).items():
        if tool not in p.get("required_checks",{}) or not probes.verified(p,tool,revision):continue
        for r in proof["evidence"][tool].get("results",[]):
            if r.get("path") not in files or r.get("exit")!=0 or not r.get("hashes") or not required<=r["hashes"].keys():continue
            if tool=="keil" and s["family"] not in ("stm32","mcu","mcu_custom"):continue
            if tool=="ard" and s["family"] not in ("arduino","avr","mcu","mcu_custom"):continue
            if tool=="keil":
                try:part=json.loads(files[r["path"]])["part"]
                except (TypeError,KeyError,ValueError):continue
                intended=re.search(r"STM32[A-Z0-9]{6,12}",s["name"].upper())
                if intended and part.upper()[:11]!=intended[0][:11]:continue
            return r.get("summary") or tool
    return ""

def inspect(p,files,external=False,revision=None):
    from quality import fingerprint
    rev=revision if revision is not None else fingerprint(p) if not external else ""
    modules=[]
    checks=[]
    for s in scopes(p):
        level=s["target"]
        tasks=owners(p,s)
        own=scope_files(p,s,files)
        active=bool(p.get("delivery_strict") or any("target" in m for m in p.get("modules",[])))
        row=dict(s,owners=[n["id"] for n in tasks],files=list(own),verified=False,detail="待交付")
        modules.append(row)
        if s["family"]=="gowin":continue
        if level=="source":
            row["verified"]=bool(own and all(k in own for t in tasks for k in t["paths"]))
            row["detail"]="已交源码，未要求构建" if row["verified"] else "待交付源码"
            if active:checks.append(dict(label=s["name"]+" · 源码齐备",module=s["id"],ok=row["verified"],required=True,
                                         fix="补齐本模块约定的全部源码。",category="implementation"))
            continue
        source=any(k.lower().endswith(INPUTS[level]) for k in own)
        result=has_output(p,s,own,rev) if source and not external else ""
        row.update(verified=bool(result),detail=result or "缺少"+NEEDS[level])
        if not active:continue
        checks.append(dict(label=s["name"]+" · 工程输入",module=s["id"],ok=source,required=True,category="implementation",
                           fix="请补齐本模块的工程输入或主入口，支持 "+"、".join(INPUTS[level])))
        checks.append(dict(label=s["name"]+" · "+NEEDS[level],module=s["id"],ok=bool(result),required=True,
                           category="evidence",fix="请启用对应检查，或关联本轮原厂输出及报告。"))
    return modules,checks

def implementation_issues(p):
    from quality import files_of
    modules,checks=inspect(p,files_of(p))
    result=[]
    for c in checks:
        if c["ok"] or c["category"]!="implementation":continue
        s=next(m for m in modules if m["id"]==c["module"])
        if not s["owners"]:continue
        staff=owners(p,s)
        owner=next((t for t in staff if t["role"] in domains.TYPES[s["kind"]]["roles"] and t["role"]!="qa"),staff[0])
        result.append(dict(task=owner["id"],category="implementation",reason=c["label"]+"缺失",fix=c["fix"]))
    return result

def _read(root,path,maximum=96*1024**2):
    from integrations import inside
    file=inside(root,path)
    require(file.is_file() and 0<file.stat().st_size<=maximum,"文件为空、已移动或超过限制")
    return file.read_bytes()

def _record(p,paths):
    from integrations import workspace,inside
    root=workspace(p["workspace"])
    require(isinstance(paths,list) and 1<=len(paths)<=64,"请选取本轮输出，最多 64 个文件")
    items=[]
    total=0
    for path in paths:
        file=inside(root,path)
        require(file.name.casefold() not in {i["name"].casefold() for i in items},"输出文件名重复")
        require(file.stat().st_mtime*1000>=max((n.get("finished") or 0 for n in p["nodes"] if n["paths"]),default=0),"结果早于本轮源码，请重新生成")
        raw=_read(root,file)
        total+=len(raw)
        require(total<=128*1024**2,"一次关联的文件不得超过 128 MB")
        items.append(dict(path=str(file),name=file.name,digest=sha(raw),size=len(raw)))
    return items

def attach(p,d):
    import quality,adapters
    from integrations import workspace
    require(d.get("confirmed") is True and d["rev"]==p["rev"] and p["status"]=="ready","请确认当前工程和证据来源")
    rev=quality.fingerprint(p)
    require(d.get("revision")==rev and p.get("validation",{}).get("revision")==rev,"当前工程或构建配置已变化，请重新验证")
    if d.get("requirement"):
        req=next((r for r in p.get("requirements",[]) if r["id"]==d["requirement"]),None)
        require(req and req["method"] in ("tool","manual","device"),"此项必须通过独立检查")
        item=_record(p,[d["path"]])[0]
        require(Path(item["path"]).suffix.lower() in (".log",".txt",".csv",".png",".jpg",".pdf",".rpt",".json",".xml"),"请提供可追溯的实测记录")
        obs=dict(revision=rev,method=req["method"],actual=text(d["actual"],800),source=text(d["source"],180),
                 file=item["name"],items=[item],passed=d.get("passed") is True)
        p.setdefault("observations",{})[req["id"]]=obs
        return
    m=next((s for s in scopes(p) if s["id"]==d.get("module")),None)
    require(m and m["target"] in SETS,"该模块不支持本类关联")
    kind=m["target"]
    items=_record(p,d["paths"])
    names=[r["name"].lower() for r in items]
    for group in SETS[kind]:require(any(k.endswith(group) for k in names),"还缺少 "+" / ".join(group))
    root=workspace(p["workspace"])
    for r in items:
        name=r["name"].lower()
        require(any(name.endswith(group) for group in SETS[kind]),"不支持的输出类型 · "+name)
        raw=_read(root,r["path"])
        if name.endswith(".hex"):adapters.hex_size(raw)
        if name.endswith((".bin",".bit",".sof",".pof",".rbf")):
            require(len(raw)>=128 and len(set(raw))>8,"编程文件为空或内容异常")
        if name.endswith((".log",".txt",".rpt",".html")):
            log=raw.decode("utf-8","replace")
            require(not re.search(r"(?im)^\s*(?:fatal|failed|error:|fail\b)|\b[1-9]\d*\s+errors?\b",log),"报告含失败记录 · "+name)
            if kind=="fpga" and not name.endswith(".log"):
                require(quality.timing_pass(log),"时序报告缺通过结论或存在违例")
        if name.endswith(".zip"):
            import zipfile,io
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                require(any(f.file_size for f in z.infolist()),"压缩工程为空")
    record=dict(revision=rev,target=kind,items=items,tool=text(d["tool"],80),version=text(d["version"],80),
                source="人工核对",configuration=text(d["configuration"],500))
    p.setdefault("vendor_outputs",{})[m["id"]]=record

def artifacts(p):
    from integrations import workspace
    from quality import fingerprint
    result={}
    for group,prefix in (("vendor_outputs","Vendor"),("observations","Measurements")):
        for key,record in p.get(group,{}).items():
            if record.get("revision")!=fingerprint(p):continue
            for item in record["items"]:
                raw=_read(workspace(p["workspace"]),item["path"])
                require(sha(raw)==item["digest"],"已关联的原厂输出已变化 · "+item["name"])
                result[f"{prefix}/{key}/"+item["name"]]=raw
    return result
