"""Project-local skill resolution. Install only packaged files or pinned, hash-checked upstream files."""
from pathlib import Path, PurePosixPath
import hashlib, io, json, os, re, tempfile, threading, urllib.request, zipfile, http.client
from team import WORKERS, ROLES, require
LIB=Path(__file__).resolve().parent/"library"
LOCK=json.loads((LIB/"registry.json").read_text("utf8"))
REMOTE=LOCK["files"]
LOCAL=Path(os.environ.get("CODEX_HOME",Path.home()/".codex"))/"skills"
MUTEX=threading.RLock()
# key, Chinese label, supported roles, matching keywords (blank = core role skill).
PACK=[
("rf-board","硬件接口与供电","hardware",""),
("rf-firmware","固件与板级适配","firmware",""),
("rf-stm32","STM32 工程配置","firmware","stm32|cubemx|\\.ioc\\b"),
("rf-renesas","瑞萨工程适配","firmware",r"瑞萨|renesas|rl78|ra[2468]|e² studio"),
("rf-mechanical","结构与装配校核","mechanical",""),
("rf-robot","机器人主控与联调","robot",""),
("rf-linux","Linux 主控与板间通信","robot software firmware backend",r"rk35|树莓派|linux|ssh|orangepi"),
("rf-app","模块接口与错误处理","software backend",""),
("rf-ui","交互设计与可访问性","frontend",""),
("rf-test","验收与回归测试","qa",""),
("rf-fpga","FPGA 时序与约束","fpga",""),
("rf-simulation","仿真模型与边界","simulation",""),
("rf-research","技术选型与证据","research","")]
UPSTREAM=[
("playwright","Playwright 浏览器测试","frontend qa","playwright|浏览器自动化|端到端网页测试"),
("pdf","PDF 文档","research software qa",r"\bpdf\b|PDF文档"),
("winui-app","WinUI 桌面应用","software frontend","winui"),
("aspnet-core","ASP.NET Core","software backend",r"asp\.net|aspnet"),
("cli-creator","命令行工具","software backend",r"命令行工具|cli 工具"),
("figma","Figma 设计交接","frontend","figma"),
("jupyter-notebook","Jupyter 实验记录","simulation research software","jupyter|ipynb")]
KNOWN={
"embedded-development":("firmware",r"mcu|stm32|嵌入式|单片机|瑞萨"),
"stm32-cubemx-build":("firmware",r"stm32|cubemx|\.ioc\b"),
"easyeda-agent":("hardware",r"立创|easyeda|lceda|\.eprj[23]?|\.esch2|\.epcb"),"solidworks-automation":("mechanical","solidworks|sldprt|sldasm|slddrw"),
"multisim-circuit-workflow":("hardware simulation","multisim"),"robot-bringup":("robot","联调|bringup|rk3588"),
"ros-robotics":("robot","ros|机器人"),"ros2-engineering-skills":("robot","ros2|ros 2"),
"kicad":("hardware","kicad"),"altium-delphi-scripts":("hardware","altium"),
"frontend-design":("frontend","前端|网页|界面"),"ui-design":("frontend","交互设计|视觉设计"),
"bom":("hardware","bom|物料清单"),"datasheets":("hardware firmware","数据手册|datasheet"),
"jlcpcb":("hardware","jlcpcb|嘉立创打样"),"spice":("hardware simulation","spice"),
"flask-api-development":("backend","flask"),"emc":("hardware","emc|电磁兼容"),
"solidworks-engineering-drawing":("mechanical","工程图|slddrw"),
"ros2-engineering":("robot","ros2|ros 2"),"lcsc":("hardware","立创商城|lcsc"),
"digikey":("hardware","digikey|得捷"),"mouser":("hardware","mouser|贸泽"),
"element14":("hardware","element14|farnell"),
"matplotlib":("software simulation","matplotlib"),"miniprogram-development":("frontend","小程序"),
"cloudbase-platform":("backend frontend software","cloudbase|云开发"),
"pcbway":("hardware","pcbway"),"ppt-master":("research","ppt|幻灯片"),
"pptx":("research",r"\bpptx\b|演示文稿"),"study":("research","学习计划")}
for suffix in ("compare-experiments","create-experiment","debug-circuit","verify-requirements","write-lab-report"):
    KNOWN["multisim-"+suffix]=("hardware simulation",re.escape("multisim-"+suffix))
LABELS={
    "altium-delphi-scripts":"Altium Designer 脚本","bom":"电子物料清单管理",
    "cloudbase-platform":"腾讯云开发","datasheets":"器件数据手册","digikey":"DigiKey 元器件选型",
    "easyeda-agent":"嘉立创 EDA 工程操作","element14":"element14 元器件检索",
    "embedded-development":"嵌入式固件开发","emc":"电磁兼容设计","flask-api-development":"Flask 接口开发",
    "frontend-design":"前端界面设计","jlcpcb":"嘉立创 PCB 制造与贴装","kicad":"KiCad 电路设计",
    "lcsc":"立创商城选型","matplotlib":"科研绘图","miniprogram-development":"微信小程序开发",
    "mouser":"Mouser 元器件检索","multisim-circuit-workflow":"Multisim 电路仿真",
    "multisim-compare-experiments":"Multisim 实验对比","multisim-create-experiment":"Multisim 实验创建",
    "multisim-debug-circuit":"Multisim 电路排查","multisim-verify-requirements":"Multisim 指标验证",
    "multisim-write-lab-report":"Multisim 实验报告","pcbway":"PCBWay 打样与制造",
    "ppt-master":"演示文稿制作","pptx":"PowerPoint 文件处理","robot-bringup":"机器人上电与联调",
    "ros-robotics":"ROS 机器人开发","ros2-engineering-skills":"ROS 2 工程开发",
    "solidworks-automation":"SOLIDWORKS 自动建模","spice":"SPICE 电路仿真",
    "stm32-cubemx-build":"STM32CubeMX 工程与构建","study":"学习与知识整理","ui-design":"交互与视觉设计"}
def valid_name(k):return isinstance(k,str) and re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,70}",k)
def sha(b):return hashlib.sha256(b).hexdigest()
def safe_leaf(root,key):
    require(valid_name(key),"无效的技能名称")
    f=root/key
    require(not f.is_symlink() and not f.is_junction() and f.resolve().parent==root.resolve(),"技能目录不能重定向")
    return f
def content(base,k):
    f=safe_leaf(base,k)/"SKILL.md"
    require(not f.is_symlink() and f.is_file() and 0<f.stat().st_size<=250000,"找不到有效的技能文件")
    raw=f.read_bytes()
    s=raw.decode("utf-8-sig")
    name=re.search(r'(?m)^name:\s*["\x27]?([\w-]+)',s[:3500])
    require(name and name.group(1)==k and s.startswith("---"),"技能名称与目录不一致")
    return s,sha(raw)
def catalog(project=None):
    items={}
    for k,title,roles,keyword in PACK+UPSTREAM:
        items[k]=dict(id=k,title=title,roles=roles.split(),keyword=keyword,source="official" if k in REMOTE else "builtin")
    if LOCAL.is_dir():
        try:local_entries=sorted(LOCAL.iterdir())
        except OSError:local_entries=[]
        for folder in local_entries:
            k=folder.name
            if not valid_name(k) or k.startswith("rf-"):continue
            try:s,_=content(LOCAL,k)
            except (OSError,ValueError):continue
            desc=re.search(r'(?m)^description:\s*(.+)',s[:4000])
            roles,keyword=KNOWN.get(k,(" ".join(WORKERS),None))
            if k in items:
                items[k]["source"]="local"
            else:
                label=desc.group(1).strip('" ') if desc else k
                if not re.search(r"\w",label):label=k
                items[k]=dict(id=k,title=LABELS.get(k,label.split("。")[0][:55]),roles=roles.split(),keyword=keyword,source="local")
    # Workspace additions are opt-in only. Never send their names or content to planning.
    if project and project.get("workspace"):
        try:
            root=base_folder(project)
            entries=sorted(root.iterdir()) if root.is_dir() else []
        except (OSError,ValueError):entries=[]
        for folder in entries:
            k=folder.name
            if not valid_name(k) or k in items:continue
            try:content(root,k)
            except (ValueError,OSError):continue
            roles=KNOWN.get(k,(" ".join(WORKERS),""))[0].split()
            items[k]=dict(id=k,title=k,roles=roles,keyword=None,source="workspace")
    return items

def valid_hints(hints,role):
    if not isinstance(hints,list):return []
    lib=catalog()
    return [k for k in hints if valid_name(k) and k in lib and lib[k]["keyword"] is not None and role in lib[k]["roles"]][:3]

def base_folder(p,create=False):
    from integrations import workspace
    root=workspace(p.get("workspace",""))
    for name in (".agents","skills"):
        sub=root/name
        require(not sub.is_symlink() and not sub.is_junction() and sub.resolve().parent==root,"技能目录不能使用目录链接")
        if create:sub.mkdir(exist_ok=True)
        root=sub
    return root

def role_set(p):
    return list(dict.fromkeys(n["role"] for n in p["nodes"] if n["role"] in WORKERS)) or p["roles"]

FILE_SKILLS={
    ".ioc":("rf-stm32","stm32-cubemx-build","embedded-development"),
    ".uvprojx":("embedded-development",),".uvproj":("embedded-development",),
    ".eprj3":("easyeda-agent",),".eprj2":("easyeda-agent",),".esch2":("easyeda-agent",),".epcb":("easyeda-agent",),
    ".sldprt":("solidworks-automation",),".sldasm":("solidworks-automation",),".slddrw":("solidworks-automation",),
    ".kicad_pro":("kicad",),".kicad_sch":("kicad",),".kicad_pcb":("kicad",),
    ".prjpcb":("altium-delphi-scripts",),".ms14":("multisim-circuit-workflow",),
    ".cir":("spice",),".spice":("spice",)}

def workspace_hints(p):
    """Bounded, local metadata scan. Return only skill IDs and known suffixes."""
    from integrations import workspace
    if not p.get("workspace"):return {}
    try:root=workspace(p["workspace"])
    except (OSError,ValueError):return {}
    found={}
    queue=[(root,0)]
    remaining=1200
    for folder,depth in queue:
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    remaining-=1
                    if remaining<0:return found
                    if entry.name.startswith(".") or entry.name.lower() in {"node_modules","deliveries","rosetteprojects","toolruns","build","__pycache__","dist","target"}:continue
                    if entry.is_symlink() or os.path.isjunction(entry.path):continue
                    if entry.is_dir(follow_symlinks=False):
                        if depth<2 and len(queue)<100:queue.append((entry.path,depth+1))
                    elif entry.is_file(follow_symlinks=False):
                        ext=Path(entry.name).suffix.lower()
                        for k in FILE_SKILLS.get(ext,()):found.setdefault(k,ext)
        except OSError:continue
    return found

def recommendations(p,lib):
    roles=role_set(p)
    detected=workspace_hints(p)
    speech=" ".join([p.get("board",""),*(m["model"] for m in p.get("modules",[])),p.get("title",""),p["goal"],*(n["title"] for n in p["nodes"]),
                     *(f["name"] for f in p.get("references",[]))])
    plans={}
    for k,t in lib.items():
        targets=[r for r in roles if r in t["roles"]]
        if not targets or t["keyword"] is None:continue
        hit=not t["keyword"] or re.search(t["keyword"],speech,re.I)
        hinted=[n["role"] for n in p["nodes"] if k in n.get("skill_hints",[]) and n["role"] in targets]
        platforms={p.get("platform"),*p.get("secondary",[])}
        chip=bool(platforms.intersection({"rf-renesas":{"ra","rx","rl78"},"rf-stm32":{"stm32"},"rf-linux":{"rk","rpi","jetson"},"stm32-cubemx-build":{"stm32"},"ros2-engineering-skills":{"ros2"},"embedded-development":{"stm32","ra","rx","rl78","esp","gd32","nrf","rp","avr","imxrt","arduino"}}.get(k,set())))
        if chip or hit or hinted or k in detected:
            if k in detected:why="检测到 "+detected[k]+" 工程文件"
            elif chip:why="平台匹配"
            elif not t["keyword"]:why="岗位推荐"
            elif hit:why="匹配 "+hit.group(0)[:35]
            else:why="架构师建议"
            plans[k]=(targets if hit or chip or k in detected else list(dict.fromkeys(hinted)),why)
    return plans

def verify_remote(folder,k):
    for name,digest in REMOTE[k].items():
        f=folder/name
        if (not f.is_file() or f.is_symlink() or f.resolve()!=f or
            f.stat().st_size>2_000_000 or sha(f.read_bytes())!=digest):return False
    return True

def inspect_project(p):
    lib=catalog(p)
    if not p:return dict(items=[],auto=True,workspace="",roles=[],error="请先选择项目")
    req=recommendations(p,lib)
    roles=role_set(p)
    error=""
    try:root=base_folder(p)
    except (ValueError,OSError) as exc:root=None;error=str(exc) if p.get("workspace") else "项目尚未绑定工作区"
    choices=p.get("skill_choices",{})
    records=p.get("skill_installed",{})
    result=[]
    for k,t in lib.items():
        digest=None
        target,reason=req.get(k,([r for r in roles if r in t["roles"]],"手动添加"))
        if not target:continue
        status="available" if t["source"]=="local" else "missing"
        if root:
            try:
                dest=safe_leaf(root,k)
                if dest.exists():
                    _,digest=content(root,k)
                    if t["source"]=="builtin":
                        status="installed" if digest==content(LIB,k)[1] else "conflict"
                    elif k in REMOTE and t["source"]=="official":
                        status="installed" if verify_remote(dest,k) else "conflict"
                    elif t["source"]=="workspace":status="installed"
                    else:status="available"
            except (OSError,ValueError):status="conflict"
        if status=="available":
            try:_,digest=content(LOCAL,k)
            except (OSError,ValueError):status="conflict"
        enabled=choices.get(k,k in req)
        rec=records.get(k,{})
        result.append(dict(id=k,title=t["title"],source=t["source"],roles=target,reason=reason,
                           recommended=k in req,enabled=enabled,status=status,
                           assigned=bool(rec and enabled and status in ("available","installed") and
                                         rec["sha"]==digest and rec["roles"]==target)))
    result.sort(key=lambda t:(not t["enabled"],not t["recommended"],t["id"]))
    return dict(items=result,roles=roles,auto=p.get("skill_auto",True),workspace=str(root or ""),error=error)

def download():
    url="https://codeload.github.com/openai/skills/zip/"+LOCK["revision"]
    with urllib.request.urlopen(url,timeout=25) as r:
        raw=r.read(16_000_001)
    require(len(raw)<16_000_001,"官方技能包过大")
    return raw

def install(root,k,archive=None):
    require(k in REMOTE or k in {t[0] for t in PACK},"该技能无可信安装源")
    destination=safe_leaf(root,k)
    require(not destination.exists(),"已有同名目录，未覆盖")
    with tempfile.TemporaryDirectory(dir=root,prefix=".incoming-") as staging:
        package=Path(staging)/k
        package.mkdir()
        if k in REMOTE:
            with zipfile.ZipFile(io.BytesIO(archive)) as z:
                for name,expected in REMOTE[k].items():
                    part=PurePosixPath(name)
                    require(not part.is_absolute() and ".." not in part.parts and "\\" not in name and ":" not in name,"上游文件路径无效")
                    member="skills-"+LOCK["revision"]+"/skills/.curated/"+k+"/"+name
                    require(z.getinfo(member).file_size<=2_000_000,"上游文件过大")
                    raw=z.read(member)
                    require(sha(raw)==expected,"上游文件校验未通过")
                    dest=package/name
                    dest.parent.mkdir(parents=True,exist_ok=True)
                    dest.write_bytes(raw)
        else:
            content(LIB,k)
            (package/"SKILL.md").write_bytes((LIB/k/"SKILL.md").read_bytes())
        content(Path(staging),k)
        require(not destination.exists(),"已存在同名技能")
        package.rename(destination)

def prepare(p,choices=None,auto=None,install_now=False,dispatch=False):
    if choices is not None:
        require(isinstance(choices,dict) and all(valid_name(k) and type(x) is bool for k,x in choices.items()),"技能选择无效")
        valid={v["id"] for v in inspect_project(p)["items"]}
        require(set(choices)<=valid,"可用技能发生变化，请刷新")
        p["skill_choices"]=dict(choices)
    p.setdefault("skill_choices",{})
    p["skill_auto"]=bool(auto) if auto is not None else p.get("skill_auto",True)
    report=inspect_project(p)
    picked=[v for v in report["items"] if v["enabled"]]
    saved={}
    issues=[]
    count=0
    archive=None
    remote_error=False
    if not p.get("workspace") and dispatch and p.get("example"):
        p.setdefault("skill_installed",{})
        return dict(ok=True,message="示例项目沿用原岗位配置")
    if not (dispatch or install_now):
        p["skill_installed"]={v["id"]:p["skill_installed"][v["id"]] for v in picked if v["assigned"]}
        return dict(ok=True,message="技能选择已保存，派工前将重新检查")
    for k,enabled in p["skill_choices"].items():
        if enabled and k not in {v["id"] for v in report["items"]}:
            issues.append(k+" · 技能已不可用，请重新保存选择")
    with MUTEX:
        for v in picked:
            k=v["id"]
            try:
                require(v["status"]!="conflict","存在不同版本或无效的同名目录，不会覆盖")
                source=LOCAL if v["status"]=="available" else base_folder(p)
                if v["status"]=="missing":
                    require(install_now or (p["skill_auto"] and dispatch),"请先安装或取消勾选")
                    if k in REMOTE and archive is None:
                        require(not remote_error,"官方源不可用")
                        remote_error=True
                        archive=download()
                    install(base_folder(p,True),k,archive)
                    count+=1
                _,digest=content(source,k)
                saved[k]=dict(roles=v["roles"],sha=digest,local=source==LOCAL,source=v["source"])
            except (OSError,ValueError,KeyError,zipfile.BadZipFile,RuntimeError,http.client.HTTPException) as e:
                issues.append(k+" · "+str(e)[:130])
    p["skill_installed"]=saved
    message=f"已分配 {len(saved)} 项技能，本次安装 {count} 项"
    if issues:message+="。待处理\n"+"\n".join(issues)
    return dict(ok=not issues,message=message)

def guidance(p,role):
    active=[(k,v) for k,v in p.get("skill_installed",{}).items() if role in v["roles"]]
    snippets=[]
    for k,v in active:
        root=LOCAL if v["local"] else base_folder(p)
        s,digest=content(root,k)
        require(v["sha"]==digest,"技能文件有更新，请重新核对 "+k)
        body=s.split("---",2)[-1].strip()
        size=min(5200,20000//len(active))
        snippets.append(dict(name=k,excerpt=body[:size],partial=len(body)>size))
    return snippets
