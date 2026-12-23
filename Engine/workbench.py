"""Project software jobs. Only the desktop selects checks, the model only supplies data."""
from contextlib import contextmanager
from pathlib import Path
import csv, hashlib, json, os, re, subprocess, tempfile, threading, time, zipfile
import adapters, integrations as it, quality, runner, tool_profiles as profiles, verification
from team import require

LOCKS={k:threading.Lock() for k in profiles.RECIPES}
LIMIT=48*1024**2
# The filename set is part of each adapter contract; never deliver arbitrary workspace files.
OUTPUTS={
 "vivimpl":"tool.log design.bit timing.rpt routing.rpt utilization.rpt drc.rpt result.txt board.xdc implement.tcl inputs.json Rebuild.zip implementation.json",
 "lc":"RelaySignals/RelaySignals.eprj3 RelaySignals/sch/Interfaces/Signals.esch2 validation.json",
 "kicad":"report.rpt","ad":"board.net","proteus":"board.net board.sdf","ult":"outline.dxf",
 "spice":"circuit.raw circuit.log circuit.cir","sw":"plate.SLDPRT","edraw":"model.stl","acad":"outline.dxf",
 "fc":"plate.FCStd plate.step","bambu":"model.stl model.3mf result.json","mx":"Board.zip",
 "keil":"Board.zip Board.hex build.log Board.bin Board.axf Board.map memory.json rebuild.log","ren":"unit.o","cubeide":"unit.o","ard":"Sketch.hex",
 "vscode":"Workspace.zip","mat":"analysis.json","td":"board.al top.v rtl.txt",
 "quartus":"board.qpf board.qsf top.v rtl.txt","esim":"points.csv","iar":"","py":""}
RECEIPT="verification.json"
def names(key):return [*OUTPUTS[key].split(),RECEIPT]
def sha(data):return hashlib.sha256(data).hexdigest()

@contextmanager
def exclusive(key,token):
    group="mx" if key=="keil" else key
    lock=LOCKS[group]
    while not lock.acquire(timeout=.2):require(not token.is_set(),"已停止")
    try:
        require(not token.is_set(),"已停止")
        if os.name!="nt" or not profiles.RECIPES[key]["helper"]:
            yield
            return
        import msvcrt
        folder=Path(os.getenv("LOCALAPPDATA",Path.home()))/"Rosette"/"Adapters"
        folder.mkdir(parents=True,exist_ok=True)
        with (folder/(group+".lock")).open("a+b") as handle:
            handle.seek(0)
            start=time.monotonic()
            while True:
                try:
                    msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
                    break
                except OSError:
                    require(not token.wait(.2),"已停止")
                    require(time.monotonic()-start<360,"其他窗口正在使用该工具")
            yield
    finally:lock.release()

def run(key,endpoint,workspace,path,files,token):
    require(key in OUTPUTS and profiles.applicable(key,path) and path in files,"请核对本轮输入文件")
    require(endpoint,"请在软件支持页检查 "+it.catalog[profiles.EXTRA.get(key,key)]["name"]+" 的安装位置与组件")
    root=it.workspace(workspace)
    body=files[path]
    record=dict(path=path,source_sha256=sha(body.encode("utf8")),mode=profiles.RECIPES[key]["mode"],tool=key)
    with exclusive(key,token), tempfile.TemporaryDirectory(prefix="Rosette-job-",ignore_cleanup_errors=True) as tmp:
        folder=Path(tmp).resolve()
        if key=="vivimpl":
            import implementation
            summary,outputs=implementation.perform(endpoint,folder,path,body,files,token)
            record["implementation"]=json.loads((folder/"implementation.json").read_text("utf8"))
        else:
            summary,outputs=adapters.perform(key,endpoint,folder,path,body,files,token)
        if key=="keil":record["firmware"]=json.loads((folder/"memory.json").read_text("utf8"))
        require(outputs==OUTPUTS[key].split(),"输出与软件配置不一致")
        require(not token.is_set(),"已停止")
        record.update(summary=summary,exit=0)
        adapters.save(folder/RECEIPT,json.dumps(record,ensure_ascii=False,indent=2))
        total=0
        hashes={}
        dest=it.newdir(root,"ToolRuns/"+key)
        for name in names(key):
            source=folder/name
            require(it.inside(folder,source)==source and source.is_file(),"未找到工具输出 "+name)
            total+=source.stat().st_size
            require(total<=LIMIT and source.stat().st_size>0,"结果为空或超过 48 MB")
            data=source.read_bytes()
            target=dest/name
            require(it.inside(root,target)==target,"输出路径已变化")
            target.parent.mkdir(exist_ok=True,parents=True)
            with target.open("xb") as f:f.write(data)
            hashes[name]=sha(data)
        record.update(hashes=hashes,folder=dest.relative_to(root).as_posix())
        return record

def verify(p,tools,token,notify,proof,owner=None):
    files=quality.files_of(p)
    for key in p.get("required_checks",{}):
        if key not in OUTPUTS:continue
        setting=p["required_checks"][key]
        planned=[k for k in files if profiles.applicable(key,k)] if setting is True else setting
        paths=[k for k in planned if not owner or k in owner["paths"] and k in files]
        if owner and not paths:continue
        title=profiles.LABELS[key]
        entry=dict(setting=setting.copy() if isinstance(setting,list) else setting,count=0,passed=False,results=[])
        proof.setdefault("evidence",{})[key]=entry
        try:
            require(0<len(paths)<=32,"需要 1 至 32 份对应输入")
            for path in paths:
                require(path in files and profiles.applicable(key,path),"已授权的输入文件缺失 · "+path)
                notify(title+" · "+path)
                try:
                    record=run(key,tools.get(key),p["workspace"],path,files,token)
                    if key=="vivimpl":
                        proof.setdefault("implementations",[]).append(dict(record["implementation"],path=path,passed=True))
                    proof["checks"].append(title+" · "+path+" · "+record["summary"])
                except adapters.InputError as exc:
                    msg=str(exc)[:600]
                    record=dict(path=path,exit=1,summary=msg)
                    proof["issues"].append(verification.issue(p,path,msg,"按工具反馈修正输入，保留原需求。"+profiles.instruction(key)))
                entry["results"].append(record)
                entry["count"]+=1
            entry["passed"]=all(r["exit"]==0 for r in entry["results"])
        except (ValueError,OSError,subprocess.SubprocessError,KeyError,TypeError,zipfile.BadZipFile,csv.Error) as exc:
            require(not token.is_set(),"已停止")
            entry["error"]=runner.short_error(str(exc))
            proof.setdefault("blocked",title+"未完成 · "+entry["error"])

def entries(required,evidence,files=None):
    for key in required:
        if key not in OUTPUTS:continue
        entry=evidence.get(key,{})
        results=entry.get("results",[])
        require(entry.get("passed") is True and entry.get("setting")==required[key] and
                0<len(results)<=32 and len(results)==entry.get("count"),"缺少有效工具记录 · "+key)
        if required[key] is not True:
            require([r["path"] for r in results]==required[key],"已选输入与结果不一致")
        elif files is not None:
            require([r["path"] for r in results]==[p for p in files if profiles.applicable(key,p)],"工具输入已变化")
        for i,r in enumerate(results,1):
            require(r["exit"]==0 and r["tool"]==key and set(r["hashes"])==set(names(key)),"工具输出清单已变化")
            if files is not None:require(r["path"] in files and r["source_sha256"]==sha(files[r["path"]].encode("utf8")),"工具源文件已变化")
            require(re.fullmatch("ToolRuns/"+key+"/[0-9]{8}-[0-9]{6}-[0-9a-f]{6}",r["folder"]),"结果目录无效")
            for name in names(key):
                yield f"Engineering/{key}/{i:02d}/{name}",r["folder"]+"/"+name,r["hashes"][name]

def artifacts(p):
    required={k:v for k,v in p.get("required_checks",{}).items() if k in OUTPUTS}
    if not required:return {}
    proof=p.get("validation",{})
    if p.get("status")=="changes" or p.get("hold"):
        required={k:v for k,v in required.items() if proof.get("evidence",{}).get(k,{}).get("passed")}
    if not required:return {}
    require(proof.get("revision")==quality.fingerprint(p),"源码已变化，请重新运行工程工具")
    root=it.workspace(p["workspace"])
    outputs={}
    total=0
    for name,path,digest in entries(required,proof.get("evidence",{}),quality.files_of(p)):
        file=root/path
        require(it.inside(root,file)==file and file.is_file(),"工程输出已移动 · "+name)
        size=file.stat().st_size
        total+=size
        require(0<size<=LIMIT and total<=128*1024**2,"请分开交付较大的工程")
        raw=file.read_bytes()
        require(sha(raw)==digest,"工程输出已变化，请重新生成 · "+name)
        outputs[name]=raw
    return outputs

def check_archive(z,base,meta):
    try:
        evidence=meta.get("evidence",{})
        for key in set(meta["required_checks"]) & OUTPUTS.keys():
            results=evidence[key]["results"]
            if not isinstance(results,list) or not 1<=len(results)<=32:return False
            for r in results:
                source=r["path"]
                if not profiles.applicable(key,source):return False
                possible=[s for s in (base+source,base+"deliverables/"+source) if s in z.namelist()]
                if len(possible)!=1 or z.getinfo(possible[0]).file_size>640000 or sha(z.read(possible[0]))!=r["source_sha256"]:return False
        for name,_,digest in entries(meta["required_checks"],evidence):
            info=z.getinfo(base+name)
            if not 0<info.file_size<=LIMIT or sha(z.read(info))!=digest:return False
        return True
    except (ValueError,TypeError,KeyError,AttributeError,zipfile.BadZipFile):return False
