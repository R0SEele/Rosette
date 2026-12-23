"""Repair routing. Only descendants of an affected task lose their current result."""
import hashlib, json, re
from pathlib import PurePosixPath
import quality
from team import require, safe_path, MAX_TASKS, MAX_PATHS

MAX_ROUNDS=5
MAX_RETRIES=2
HDL=(".v",".sv",".vhd",".vhdl")

def design_path(path):
    return path.lower().endswith(HDL) and not re.search(r"(^|/)(tb/|tb_)",path,re.I)

def integration_files(p,tasks):
    """Add predictable missing native inputs before approval. Never invent pin or clock values."""
    if not quality.gowin(p):return []
    paths=[k for n in tasks for k in n["paths"]]
    wanted=[]
    if not any(map(design_path,paths)):wanted.append("fpga/rtl/top.v")
    if quality.target(p)!="source":
        for name in ("design.gprj","pins.cst","clock.sdc"):
            if not any(k.lower().endswith(PurePosixPath(name).suffix) for k in paths):
                wanted.append("fpga/"+name)
    return wanted

def plan(p,tasks):
    extra=integration_files(p,tasks)
    if not extra:return
    owners=[n for n in tasks if n["role"]=="fpga"]
    if not owners and "fpga" not in p["roles"]:return
    instruction="集成完整工程，核对顶层、器件、依赖和相对引用。仅使用已证实的板卡引脚和时钟，禁止猜测。"
    if len(tasks)<MAX_TASKS:
        tasks.append(dict(id=f"T{len(tasks)+1}",role="fpga",title="集成工程与约束",brief=instruction,
                         check="核对所有设计文件、板级接口及必要约束，排除测试台。",skills=[],
                         paths=extra,depends=[n["id"] for n in tasks]))
    elif owners and len(owners[-1]["paths"])+len(extra)<=MAX_PATHS:
        owners[-1]["paths"]+=extra
        owners[-1]["brief"]+="\n"+instruction

def owner(p,path=""):
    workers=p["nodes"][1:-1]
    exact=next((n for n in workers if path and path in n["paths"]),None)
    return (exact or next((n for n in reversed(workers) if n["role"]=="fpga"),None)
            or next((n for n in workers if any(map(design_path,n["paths"]))),workers[-1]))["id"]

def native_issues(p):
    if not quality.gowin(p):return []
    files=quality.files_of(p)
    problems=[]
    report=quality.inspect(p)
    for module in report["modules"]:
        if module["family"]!="gowin":continue
        checks=[c for c in report["checks"] if c.get("module")==module["id"] and c.get("category")=="native"]
        for check,ext in zip(checks,(HDL,".gprj",".cst",".sdc")):
            if check["ok"] or not check["required"]:continue
            path=next((k for k in module["files"] if k.lower().endswith(ext) and (ext!=HDL or design_path(k))),"")
            task=owner(p,path) if path or not module["owners"] else module["owners"][-1]
            problems.append(dict(task=task,category="implementation",reason="未满足交付目标 · "+check["label"],fix=check["fix"]))
    return problems

def additions(p,requested):
    """A repair may extend a task inside its existing role, never take over another file."""
    workers={n["id"]:n for n in p["nodes"][1:-1]}
    used={k.casefold() for n in workers.values() for k in n["paths"]}
    extra={}
    require(isinstance(requested,list) and len(requested)<=8,"一次最多补充 8 个文件")
    for item in requested:
        task=item["task"]
        require(task in workers,"补充文件需要指定负责人")
        n=workers[task]
        path=safe_path(item["path"])
        key=path.casefold()
        if path in n["paths"] or path in extra.get(task,[]):continue
        require(path.startswith(n["role"]+"/"),"补充文件须在对应岗位目录内")
        require(not any(key==k or key.startswith(k+"/") or k.startswith(key+"/") for k in used),"补充文件与已有任务冲突")
        require(not quality.gowin(p) or not key.endswith((".fs",".hex")),"禁止用文本补充位流")
        require(len(n["paths"])+len(extra.get(task,[]))<MAX_PATHS,"单项任务文件过多")
        extra.setdefault(task,[]).append(path)
        used.add(key)
    return extra

def signature(p,issues):
    # Ignore rewording, unrelated regenerated files and line endings.
    tasks=sorted({i["task"] for i in issues})
    files={f["path"]:f["content"].replace("\r\n","\n").strip()
           for n in p["nodes"] if n["id"] in tasks for f in n["result"]["files"]}
    return hashlib.sha256(json.dumps([tasks,files],sort_keys=True).encode()).hexdigest()

def invalidate(p,targets,issues,extra=None):
    dirty=set(targets)
    for n in p["nodes"]:
        key=n["id"]
        if dirty.intersection(n["depends"]):dirty.add(key)
        if key not in dirty:continue
        if n["paths"]:
            if n["result"]:n["previous"]=n["result"]
            notes=[i for i in issues if i["task"]==key]
            if notes or n["result"]:n["review_notes"]=notes
            n["paths"].extend((extra or {}).get(key,[]))
            n["retry_count"]=0
        n.update(state="pending",result=None,started=None,finished=None,error="")
        for field in ("retry_hint","partial","batch_run","small_batches","receipt","checkpoint"):n.pop(field,None)
        n.pop("used_skills",None)
    for k in ("delivery","build","builds","build_candidates","validation","hold","phase","build_candidate","build_input"):p.pop(k,None)
    p["status"]="working"
    return sorted(dirty-{"review"})

def clear(p):
    for k in ("repair","hold","build_candidates","builds","validation","phase","build_candidate","build_input","improvement","baseline","optimizing"):p.pop(k,None)

def stage(p):
    if p["status"]=="working":
        if p.get("phase"):return p["phase"]
        if p.get("improvement"):return "assigning"
        if p.get("optimizing") and not p.get("repair") and any(n["state"]!="done" for n in p["nodes"][1:-1]):return "optimizing"
        if p.get("repair",{}).get("round"):
            return "rechecking" if all(n["state"]=="done" for n in p["nodes"][1:-1]) else "repairing"
        if all(n["state"]=="done" for n in p["nodes"][1:-1]):return "checking"
    return p["status"]
