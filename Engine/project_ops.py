"""Import native source trees without executing them. All edits create Rosette revisions."""
from collections import defaultdict
from pathlib import Path, PurePosixPath
import ast, copy, difflib, json, os, re, stat, zipfile
import contracts, delivery, domains, quality, repair, shared, verification
from team import MAX_PATHS, MAX_TASKS, WORKERS, ROLES, node, require, safe_path, text, validate_work

SKIP=set(".git .svn .hg .idea .vs .vscode .agents .rosette venv .venv node_modules __pycache__ bin obj target build dist cache deliveries drafts rosetteprojects toolruns".split())
TYPES=set("md rst txt json csv yaml yml toml xml lock cfg ini properties py pyw c cpp cc cxx h hpp s asm ld cmake mk cs csproj sln fsproj vb fs rs ts tsx js jsx cjs mjs css html htm java go dart kt ino ioc uvprojx uvproj sct ewp eww v sv vhd vhdl vh svh cst sdc xdc gprj qsf qpf xpr pcf lpf dxf scad obj step stp kicad_pro kicad_sch kicad_pcb net cir spice m ipynb msg action srv urdf xacro launch ui qml sql sh".split())
NATIVE=set("sldprt sldasm slddrw fcstd schdoc pcbdoc epro epro2 ms14 slx 3mf stl png jpg pdf".split())
ENTRY=set("main.py main.c main.cpp program.cs app.py pyproject.toml requirements.txt package.json cmakelists.txt makefile cargo.toml go.mod dockerfile package.xml index.html".split())
BLOCKED=re.compile(r"(?i)(?:^|/)(?:\.env(?:\.|$)|.*(?:passwd|password|secret|credentials?|token|auth\.json|id_rsa|id_ed25519|\.pem|\.pfx|\.key|\.kdbx|\.p12)(?:[._-]|$))")
PRIVATE=re.compile(r"(?i)(?:-----BEGIN [\w ]*PRIVATE KEY-----|(?:api[_-]?key|access[_-]?token|password|client_secret)\s*[=:]\s*['\"]?[^\s{}\x24\"]{6,}|(?:sk-|ghp_)[\w-]{18,})")

def role_for(path):
    low=path.lower()
    ext=PurePosixPath(low).suffix
    if re.search(r"(?:^|/)(?:test[s_]|\w+_test\.|tb_)",low):return "qa"
    if ext in (".v",".sv",".vhd",".vhdl",".vh",".svh",".cst",".sdc",".xdc",".gprj",".qsf",".qpf",".xpr"):return "fpga"
    if ext in (".ioc",".uvprojx",".uvproj",".sct",".ewp",".eww",".ino",".asm",".s",".ld") or re.search(r"(^|/)(firmware|drivers|core|hal)/",low):return "firmware"
    if ext.startswith(".kicad") or ext==".net":return "hardware"
    if ext in (".cir",".spice",".m"):return "simulation"
    if ext in (".urdf",".xacro",".msg",".srv",".action") or low.endswith("package.xml"):return "robot"
    if ext in (".scad",".dxf",".obj",".step",".stp"):return "mechanical"
    if ext in (".css",".tsx",".html",".jsx",".htm"):return "frontend"
    return "software"

def head(folder):
    """Do not load repository hooks, configuration or invoke Git on untrusted inputs."""
    git=folder/".git"
    if not git.is_dir() or git.is_symlink() or git.is_junction():return ""
    try:
        path=git/"HEAD"
        if path.is_symlink() or not path.is_file() or path.stat().st_size>1024:return ""
        value=path.read_text("utf8").strip()
        if re.fullmatch(r"ref: refs/heads/[\w./-]+",value):
            path=(git/value[5:]).resolve(strict=True)
            if not path.is_relative_to(git) or path.stat().st_size>1024:return ""
            value=path.read_text("ascii").strip()
        return value if re.fullmatch("[0-9a-f]{40,64}",value) else ""
    except (OSError,UnicodeError):return ""

def sources(path):
    if path.is_file() and path.suffix.lower()==".zip":
        require(path.stat().st_size<=160*1024**2,"工程压缩包超过 160 MB")
        with zipfile.ZipFile(path) as z:
            require(len(z.infolist())<=6000 and sum(i.file_size for i in z.infolist())<=320*1024**2,"工程文件过多或超出解压上限")
            for item in z.infolist():
                if item.is_dir():continue
                name=item.filename
                require(not item.flag_bits&1 and not stat.S_ISLNK(item.external_attr>>16) and
                        not re.search(r"[:\\\x00-\x1f]",name) and not {"",".",".."}&set(name.split("/")),"压缩包包含异常路径、链接或加密文件")
                if SKIP.intersection(p.lower() for p in name.split("/")[:-1]):continue
                yield name,item.file_size,lambda info=item:z.read(info)
        return
    folder=path if path.is_dir() else path.parent
    require(folder.is_dir() and folder.parent!=folder and not folder.is_symlink() and not folder.is_junction(),"请选择具体的工程目录")
    count=0
    for root,dirs,files in os.walk(folder,followlinks=False):
        base=Path(root)
        dirs[:]=sorted(n for n in dirs if n.lower() not in SKIP and not n.startswith(".") and
                       not (base/n).is_junction() and not (base/n).is_symlink() and len((base/n).relative_to(folder).parts)<6)
        for name in sorted(files):
            count+=1
            require(count<=6000,"目录文件过多，请选择更具体的子工程")
            f=base/name
            if f.is_symlink() or not f.is_file() or f.stat().st_nlink!=1:continue
            require(f.resolve().is_relative_to(folder),"文件已移出工程目录")
            def load(file=f):
                require(not file.is_symlink() and file.resolve().is_relative_to(folder),"工程路径已变化")
                with file.open("rb") as fp:return fp.read(640001)
            yield f.relative_to(folder).as_posix(),f.stat().st_size,load

def index(source):
    path=Path(source)
    require(path.is_absolute() and path.exists() and not path.is_symlink() and not path.is_junction(),"请选择有效的本机文件夹、工程或 ZIP")
    path=path.resolve(strict=True)
    rows=[];bodies={};ignored=0;native=[];names=set();size=0
    repo=head(path if path.is_dir() else path.parent) if path.suffix.lower()!=".zip" else ""
    for name,length,reader in sources(path):
        low=name.casefold()
        require(low not in names,"工程内文件名重复 · "+name)
        names.add(low)
        ext=low.rsplit(".",1)[-1]
        if BLOCKED.search(low) or not length:
            ignored+=1
            continue
        if ext in NATIVE:
            native.append(dict(path=name,size=length))
            continue
        if ext not in TYPES and PurePosixPath(low).name not in ENTRY or length>640000:
            ignored+=1
            continue
        try:
            safe_path(name)
            data=reader()
            body=data.decode("utf-8-sig")
            require(len(body)<=160000 and body.strip() and "\0" not in body and not PRIVATE.search(body),"已排除")
        except (ValueError,OSError):
            ignored+=1
            continue
        size+=len(data)
        require(size<=12*1024**2 and len(rows)<850,"超过工程副本上限（850 份或 12 MB），请选择子工程")
        bodies[name]=body
        role=role_for(name)
        entry=PurePosixPath(low).name in ENTRY or ext in ("sln","csproj","uvprojx","gprj","kicad_pro","xpr","ewp","ioc","qpf")
        rows.append(dict(path=name,size=length,role=role,entry=entry,digest=shared.digest(body)))
    require(rows,"未找到可安全导入的 UTF-8 工程文件，请选择包含源码的目录，专有二进制可作为工程资料关联")
    return dict(title=path.stem[:44] or "已有工程",rows=rows,bodies=bodies,ignored=ignored,native=native[:100],
                git=repo,source="ZIP" if path.suffix.lower()==".zip" else "Git 工作副本" if repo else "普通工程",
                digest=delivery.sha(json.dumps(rows,ensure_ascii=False,sort_keys=True).encode()))

def preview(info):
    return {k:v for k,v in info.items() if k!="bodies"}

def intake(info,selected,goal):
    require(isinstance(selected,list) and selected and len(set(selected))==len(selected) and
            set(selected)<=info["bodies"].keys(),"请选择已预览的文件")
    bodies={k:v for k,v in info["bodies"].items() if k in selected}
    groups=defaultdict(list)
    for name in bodies:groups[role_for(name)].append(name)
    nodes=[]
    for role in ("hardware","mechanical","fpga","firmware","robot","simulation","software","frontend","qa"):
        batch=[];amount=0
        def flush():
            if not batch:return
            key=f"T{len(nodes)+1}"
            deps=[t["id"] for t in nodes if t["role"]=="hardware" and role in ("firmware","fpga","mechanical")
                  or role=="qa" and t["role"]!="qa" or t["role"]=="software" and role=="frontend"]
            nodes.append(dict(id=key,role=role,title=ROLES[role][0]+" · "+batch[0][:35],stage="接手",subsystem=role,
                              paths=list(batch),depends=deps,module="M1"))
        for name in sorted(groups.get(role,[])):
            if len(batch)>=MAX_PATHS or amount+len(bodies[name])>360000:
                flush()
                batch=[];amount=0
            batch.append(name);amount+=len(bodies[name])
        flush()
    require(len(nodes)<=MAX_TASKS,"文件分组超过 48 个任务，请按子系统接手")
    temp=dict(nodes=[{},*[dict(n,result=dict(files=[dict(path=k,content=bodies[k]) for k in n["paths"]])) for n in nodes],{}],
              collaboration=True)
    result=verification.static(temp)
    overview=dict(origin=info["source"],git=info["git"],entries=[r["path"] for r in info["rows"] if r["entry"] and r["path"] in selected],
                  ignored=info["ignored"]+len(info["rows"])-len(selected),total=len(bodies),
                  baseline=result["issues"],checks=result["checks"])
    return dict(nodes=nodes,contract="保留原目录、相对引用、已有行为和工程文件，所有编辑在副本进行。",
                acceptance=text(goal,2000),quality=dict(issues=result["issues"]),_files=bodies,
                _intake=dict(overview=overview,digests={k:shared.digest(v) for k,v in bodies.items()}))

def task_summary(p):
    return {t["id"]:t for t in p["nodes"] if t["paths"]}

def change_type(path,old,new,p):
    if old==new:return "unchanged"
    if path.endswith(".py"):
        try:
            if ast.dump(ast.parse(old))==ast.dump(ast.parse(new)):return "comment"
        except (ValueError,SyntaxError,RecursionError):pass
    for r in p.get("interfaces",[]):
        if path in r["source"] and contracts.locate(path,old,r["name"])!=contracts.locate(path,new,r["name"]):return "interface"
    return "implementation"

def impact(p,changed,category="implementation"):
    tasks=task_summary(p)
    require(set(changed)<=tasks.keys(),"变更包含无效任务")
    affected=set(changed)
    if category!="comment":
        for t in tasks.values():
            if affected.intersection(t["depends"]):affected.add(t["id"])
    return [k for k in tasks if k in affected]

def diff(p,other):
    a,b=quality.files_of(other),quality.files_of(p)
    current={k:t["id"] for t in p["nodes"] for k in t["paths"]}
    result=[]
    for path in sorted(set(a)|set(b)):
        if a.get(path)==b.get(path):continue
        before,after=a.get(path,""),b.get(path,"")
        category=change_type(path,before,after,p)
        owner=current.get(path)
        result.append(dict(path=path,change="新增" if path not in a else "删除" if path not in b else "修改",
                   category=category,owner=owner,affected=impact(p,[owner],category) if owner else [],
                   before=shared.digest(before),after=shared.digest(after)))
    return result

def patch_text(old,new,path):
    return "".join(difflib.unified_diff(old.splitlines(keepends=True),new.splitlines(keepends=True),
                                       fromfile="原版本/"+path,tofile="当前/"+path,n=3))[:70000]

def review_again(p):
    review=p["nodes"][-1]
    review.update(state="pending",result=None,role="review",title="交叉审查",error="",started=None,finished=None)
    for key in ("build","delivery","shared","undo_remove","observations","vendor_outputs","permissions","toolchain","deployment"):
        p.pop(key,None)
    repair.clear(p)
    p["status"]="approval"

def apply_patch(p,edits):
    require(isinstance(edits,list) and 1<=len(edits)<=80,"请指定 1 到 80 个文件")
    tasks=task_summary(p)
    current=quality.files_of(p)
    changed=set();dirty=set();seen=set()
    for row in edits:
        path=safe_path(row["path"])
        require(path in current and path not in seen and shared.digest(current[path])==row["base"],"文件已变化，请重新对比 · "+path)
        seen.add(path)
        body=row["content"]
        require(isinstance(body,str) and not PRIVATE.search(body),"文件中包含疑似私密配置，不能合并")
        cat=change_type(path,current[path],body,p)
        if cat=="unchanged":continue
        task=next(t for t in tasks.values() if path in t["paths"])
        updated=copy.deepcopy(task["result"])
        next(f for f in updated["files"] if f["path"]==path)["content"]=body
        task["result"]=validate_work(updated,task)
        changed.add(task["id"])
        dirty.update(impact(p,[task["id"]],cat))
        for field in ("receipt","checkpoint","session"):task.pop(field,None)
    require(changed,"没有可合并的新变化")
    for key in changed:
        task=tasks[key]
        task["edition"]=task.get("edition",0)+1
        task["result"].update(summary="人工合并后待复验",verification="未验证")
    if dirty-changed:repair.invalidate(p,dirty-changed,[])
    for t in tasks.values():
        if t["state"]=="done" and t.get("receipt") and set(t["receipt"]["inputs"])&changed:t.pop("receipt",None)
    review_again(p)
    return sorted(dirty)

def add_task(p,d):
    tasks=task_summary(p)
    require(len(tasks)<MAX_TASKS,"已达 48 项任务")
    role=d["role"]
    require(role in WORKERS,"请选择专业岗位")
    paths=[safe_path(x) for x in d["paths"]]
    require(1<=len(paths)<=MAX_PATHS,"一项任务最多 24 个文件")
    owned={x.casefold() for n in tasks.values() for x in n["paths"]}
    for path in paths:
        require(path.startswith(role+"/"),"新文件应放在对应岗位目录")
        key=path.casefold()
        require(not any(a==key or key.startswith(a+"/") or a.startswith(key+"/") for a in owned),"文件已有负责人 · "+path)
        require(not quality.gowin(p) or not key.endswith((".fs",".hex")),"编程文件只能来自工具")
        owned.add(key)
    if d.get("new_module"):
        candidate=dict(modules=[*domains.modules_for(p),d["new_module"]])
        domains.normalize(candidate)
        p.update(candidate)
    module=d.get("module","M1")
    require(module in {s["id"] for s in delivery.scopes(p)},"请选择已有模块")
    key="T"+str(1+max([int(k[1:]) for k in tasks] or [0]))
    deps=d["depends"]
    require(isinstance(deps,list) and set(deps)<=tasks.keys(),"前置任务无效")
    task=node(key,role,text(d["title"],60),text(d["brief"],4000),text(d["check"],1400),paths,list(dict.fromkeys(deps)) or ["plan"])
    task.update(stage=text(d.get("stage","增补"),40),module=module,subsystem=text(d.get("subsystem","增补"),60))
    p["nodes"].insert(-1,task)
    if role not in p["roles"]:p["roles"].append(role)
    shared.update_edges(p,{k:t["depends"] for k,t in task_summary(p).items()})
    review_again(p)
    return key

def revise_edges(p,edits):
    tasks=task_summary(p)
    require(isinstance(edits,dict) and set(edits)<=tasks.keys(),"依赖修改无效")
    seen=set();changed=set()
    for key,t in tasks.items():
        if key in edits:
            deps=edits[key]
            require(isinstance(deps,list) and set(deps)<=seen,"仅能依赖更早的任务")
            if set(t["depends"])-{"plan"}!=set(deps):changed.add(key)
            t["depends"]=list(dict.fromkeys(deps)) or ["plan"]
        seen.add(key)
    require(changed,"依赖未变化")
    contracts.interfaces(p.get("interfaces",[]),p["nodes"])
    shared.update_edges(p,{k:t["depends"] for k,t in tasks.items()})
    dirty=repair.invalidate(p,changed,[])
    review_again(p)
    return dirty

def diagnostics(p):
    baseline=p.get("intake",{}).get("overview",{}).get("baseline",[])
    current=p.get("validation",{}).get("issues",[])
    known={r["reason"] for r in baseline}
    return dict(baseline=baseline,new=[r for r in current if r["reason"] not in known],
                remaining=[r for r in current if r["reason"] in known],
                resolved=[r for r in baseline if r["reason"] not in {x["reason"] for x in current}] if p.get("validation") else [])
