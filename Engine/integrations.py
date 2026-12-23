"""Explicit, typed desktop operations. No model-controlled command lines."""
import json,os,shutil,subprocess,re,time,uuid,threading,zipfile,xml.etree.ElementTree as ET
from pathlib import Path
from team import text,require,WORKERS,safe_path
import domains

ROOT=Path(__file__).resolve().parent
HIDDEN=getattr(subprocess,"CREATE_NO_WINDOW",0)
groups=domains.FAMILIES
catalog={}
def add(key,name,role,platforms,ext,paths,note=""):
    catalog[key]=dict(id=key,name=name,roles=role.split(),platforms=platforms.split(),ext=ext.split(),paths=paths.split("|"),note=note)

add("lc","嘉立创 EDA 专业版","hardware","","eprj3 eprj2 eprj epro2 epro esch2 epcb2 esch epcb json","lceda-pro/lceda-pro.exe|easyeda-pro/easyeda-pro.exe","生成专业版 EPRJ3 信号草图，调用本机客户端校验图页。支持工程索引、图页源码和归档目录预览。")
add("kicad","KiCad","hardware","","kicad_pro kicad_pcb kicad_sch","KiCad/*/bin/kicad.exe|KiCad/bin/kicad.exe")
add("ad","Altium Designer","hardware","","prjpcb schdoc pcbdoc","Altium/*/X2.exe")
add("multi","NI Multisim","hardware simulation","","ms14 ms13 ms12 cir","National Instruments/Circuit Design Suite */multisim.exe","本机自动化组件可用时，从 .cir 生成可编辑的 .ms14，回读元件和引脚，执行工作点、直流扫描或瞬态仿真。支持 R、L、C 和独立电源。")
add("proteus","Proteus","simulation hardware firmware","","pdsprj dsn","Proteus */BIN/PDS.exe")
add("ult","NI Ultiboard","hardware","","ewprj ewpcb","National Instruments/Circuit Design Suite */ultiboard.exe")
add("spice","LTspice","simulation hardware","","asc cir net","ADI/LTspice/LTspice.exe|ADI/LTspice*/LTspice.exe|LTC/LTspiceXVII/XVIIx64.exe")
add("sw","SOLIDWORKS","mechanical","","sldprt sldasm slddrw step stp dxf","SOLIDWORKS Corp/SOLIDWORKS/SLDWORKS.exe","生成四孔安装板 SLDPRT 并重开校验，或生成 DXF 板框。可打开零件、装配体和工程图。")
add("edraw","eDrawings","mechanical","","sldprt sldasm slddrw eprt easm edrw stl","SOLIDWORKS Corp/eDrawings/EModelViewer.exe")
add("acad","AutoCAD","mechanical","","dwg dxf","Autodesk/AutoCAD */acad.exe")
add("fc","FreeCAD","mechanical","","fcstd step stp dxf","FreeCAD*/bin/freecad.exe|FreeCAD */bin/FreeCAD.exe")
add("bambu","Bambu Studio","mechanical","","3mf stl obj","Bambu Studio/bambu-studio.exe","打开模型，打印由操作员确认。")
add("mx","STM32CubeMX","firmware","stm32","ioc","STM32CubeMX/STM32CubeMX.exe|STMicroelectronics/STM32Cube/STM32CubeMX/STM32CubeMX.exe","读取 IOC 配置，按本机芯片库生成新的 MDK 基线工程。")
add("keil","Keil µVision 5","firmware","stm32 ra gd32 nrf imxrt","uvprojx uvproj","Keil_v5/UV4/UV4.exe|Keil/UV4/UV4.exe","读取目标和芯片，显式构建与日志回读。禁止自动下载到设备。")
add("cubeide","STM32CubeIDE","firmware","stm32","project cproject","ST/STM32CubeIDE*/STM32CubeIDE/stm32cubeide.exe","使用独立的 IDE 工作区。已有项目需从 IDE 导入。")
add("ren","瑞萨 e² studio / FSP","firmware","ra rx rl78","project cproject xml","Renesas/RA/*/eclipse/e2studio.exe|Renesas/e2_studio*/eclipse/e2studio.exe","读取 configuration.xml 和工程描述。使用独立 IDE 工作区。芯片系列支持取决于已安装工具链。")
add("iar","IAR Embedded Workbench","firmware","stm32 ra rx rl78 gd32 nrf imxrt avr","eww ewp","IAR Systems/*/common/bin/IarIdePm.exe","共享工程核对 EWP 的配置和本地文件引用。构建需在 IAR 内完成。")
add("arm","Arm Compiler 6","firmware","stm32 ra gd32 nrf imxrt","","Keil_v5/ARM/ARMCLANG/bin/armclang.exe|Keil/ARM/ARMCLANG/bin/armclang.exe","派工时指定 Cortex-M 内核，逐个编译固件 C 文件。仅生成临时目标文件，不链接或烧录。")
add("node","Node.js","software frontend backend qa","","","nodejs/node.exe","派工时可要求检查 JavaScript 语法。不会运行脚本或安装依赖。")
add("ard","Arduino IDE","firmware","arduino esp rp","ino","Arduino IDE/Arduino IDE.exe")
add("vscode","Visual Studio Code","software frontend backend firmware robot fpga qa","","code-workspace py c h cpp txt md json v sv vhd ts js html css rs","Microsoft VS Code/Code.exe","打开产品目录或源码。扩展由本机环境提供。")
add("mat","MATLAB / Simulink","simulation robot","","m mlx slx mdl","Matlab*/bin/matlab.exe|MATLAB/*/bin/matlab.exe","可运行 MATLAB 代码分析器。脚本与模型需要在软件内手动运行。")
add("py","PyCharm","software robot backend qa","","py ipynb","PyCharm*/bin/pycharm64.exe")
add("viv","AMD Vivado","fpga","amd7 ultrascale zynq","xpr","Xilinx/Vivado/*/bin/vivado.bat|AMD/Vivado/*/bin/vivado.bat|Vivado*/Vivado/*/bin/vivado.bat","可启动 Vivado。在派工时可选择 XSim 行为仿真。独立单时钟设计可按 .vivado.json 构建 .bit，并核对时序与布线。")
add("gowin","GOWIN FPGA Designer · 高云","fpga","gowin","gprj cst sdc v sv vhd","Gowin/Gowin*/IDE/bin/gw_ide.exe|Gowin*/IDE/bin/gw_ide.exe|Gowin/*/IDE/bin/gw_ide.exe|Gowin/IDE/bin/gw_ide.exe","可打开工程。派工时可启用受限工程自动构建，使用同目录的 gw_sh.exe，不下载到开发板。")
add("td","安路 TD","fpga","anlogic","al","TD*/bin/td.exe")
add("quartus","Intel Quartus","fpga","cyclone arria","qpf qsf","intelFPGA*/*/quartus/bin64/quartus.exe|altera*/*/quartus/bin64/quartus.exe")
add("imager","Raspberry Pi Imager","robot firmware","rpi","","Raspberry Pi Ltd/Imager/rpi-imager.exe","可用发布方的 SHA-256 核对工作区镜像。写卡由你在软件内手动确认。")
add("ssh","Windows OpenSSH","robot firmware software","rk rpi jetson imx allwinner x86 soc_custom","","Windows/System32/OpenSSH/ssh.exe","在设备面板验证已登记的主控，或打开交互终端。")

add("esim","ESim 工控学习平台","simulation hardware","","","ESim/ESim.exe","仅启动软件，工程在应用内打开。")
add("moba","MobaXterm","robot firmware software","","","MobaXterm/MobaXterm.exe|MobaXterm/MobaXterm/MobaXterm.exe|Mobatek/MobaXterm/MobaXterm.exe","可在设备连接页选择已登记的主控，用 MobaXterm 打开 SSH 终端。首次连接请核对主机指纹。")

ALIASES={
    "esim":["ESim"],"lc":["立创EDA","嘉立创EDA","立创EDA专业版","LCEDA Pro","EasyEDA Pro","嘉立创EDA(专业版)"],
    "mx":["CubeMX","STM32 Cube MX"],"keil":["Keil","Keil5","Keil MDK","MDK5","uVision5","Keil uVision5","Keil MDK5"],
    "cubeide":["CubeIDE"],"ren":["e2studio","e² studio","瑞萨e2studio","FSP"],"vscode":["VS Code"],
    "mat":["MATLAB","Simulink"],"viv":["Vivado","Xilinx Vivado"],"td":["TD","Anlogic TD"],
    "gowin":["GOWIN","GOWIN EDA","高云","高云EDA","GOWIN FPGA Designer","gw_ide"],
    "multi":["Multisim","Multisim14","Multisim14.0"],"ult":["Ultiboard"],"ad":["AD","Altium"],
    "sw":["SW"],"iar":["IAR"],"ard":["Arduino"],"quartus":["Quartus","Quartus Prime"],
    "ssh":["OpenSSH","SSH"],"imager":["RPI Imager"],"bambu":["拓竹","拓竹 Studio"]}

for key,tool in catalog.items():tool["aliases"]=ALIASES.get(key,[])

def local_path(p):
    if os.name=="nt" and not re.fullmatch(r"[A-Za-z]:",p.drive):return False
    return p.is_absolute()

def installation_bases():
    bases=[Path(os.environ.get(k,fallback)) for k,fallback in
           (("ProgramFiles","C:/Program Files"),("ProgramFiles(x86)","C:/Program Files (x86)"),
            ("LOCALAPPDATA",str(Path.home()/"AppData/Local")))]
    bases.append(bases[-1]/"Programs")
    if os.name=="nt":
        import ctypes
        for root in os.listdrives():
            if ctypes.windll.kernel32.GetDriveTypeW(root)!=3:continue
            bases.extend(Path(root)/part for part in ("","Software/Work","Software","Programs","Program Files",
                                                    "Program Files (x86)","Tools","Apps","软件","开发工具"))
    return [p for p in dict.fromkeys(bases) if p.is_dir()]

def registered_paths(names):
    """Use only installation paths. Never evaluate uninstall strings or icon commands."""
    if os.name!="nt":return
    import winreg as reg
    def value(key,field):
        try:
            raw=reg.QueryValueEx(key,field)[0]
            if not isinstance(raw,str):return ""
            return os.path.expandvars(raw).strip()
        except OSError:return ""
    root=r"Software\Microsoft\Windows\CurrentVersion"
    for hive in (reg.HKEY_CURRENT_USER,reg.HKEY_LOCAL_MACHINE):
        for view in (reg.KEY_WOW64_64KEY,reg.KEY_WOW64_32KEY):
            for section in ("App Paths","Uninstall"):
                try:
                    with reg.OpenKey(hive,root+"\\"+section,0,reg.KEY_READ|view) as entries:
                        for i in range(reg.QueryInfoKey(entries)[0]):
                            try:
                                name=reg.EnumKey(entries,i)
                                if section=="App Paths" and name.casefold() not in names:continue
                                with reg.OpenKey(entries,name) as sub:
                                    icon=value(sub,"" if section=="App Paths" else "DisplayIcon")
                                    if icon:
                                        path=Path(re.sub(r",\s*-?\d+$","",icon).strip('" '))
                                        if local_path(path) and path.name.casefold() in names:yield path
                                    if section=="Uninstall":
                                        home=Path(value(sub,"InstallLocation").strip('" '))
                                        if local_path(home) and home.parent!=home:yield home
                            except (ValueError,OSError):continue
                except OSError:continue

def scan_directories(roots,names,issues):
    from collections import deque
    seen=set()
    for folder in roots:
        root=Path(folder)
        if not local_path(root) or root.parent==root or not root.is_dir():
            issues.append(f"目录不可用  {root}")
            continue
        queue=deque([(root,0)])
        limit=10000
        skipped=False
        while queue and limit>0:
            base,level=queue.popleft()
            if base in seen:continue
            seen.add(base)
            limit-=1
            try:
                with os.scandir(base) as entries:
                    for e in entries:
                        if e.is_symlink() or e.is_junction():continue
                        name=e.name.casefold()
                        if e.is_dir(follow_symlinks=False):
                            if name not in {"node_modules",".git","$recycle.bin","__pycache__"}:
                                if level<9 and len(queue)<10000:queue.append((Path(e.path),level+1))
                                else:skipped=True
                        elif name in names and e.is_file(follow_symlinks=False):yield Path(e.path)
            except OSError:skipped=True
        if queue or skipped:issues.append(f"部分子目录不可访问或超过扫描范围，请缩小目录  {root}")

def discover(custom,roots=(),issues=None):
    bases=installation_bases()
    names={Path(p).name.casefold():k for k,t in catalog.items() for p in t["paths"]}
    found={}
    def consider(path,source):
        key=names.get(path.name.casefold())
        if key and key not in found and local_path(path) and path.is_file():
            found[key]=(str(path),source)
    for key,t in custom.items():
        path=Path(t["path"])
        if path.is_file():found[key]=(str(path),"手动指定")
    for path in scan_directories(roots,names,issues if issues is not None else []):
        consider(path,"自选目录")
    # Prefer canonical launchers over similarly named internal helper programs.
    for key,t in catalog.items():
        for pattern in t["paths"]:
            for base in bases:
                if key in found:break
                for path in sorted(base.glob(pattern),reverse=True) if "*" in pattern else [base/pattern]:
                    consider(path,"常用目录")
    installs=set()
    for path in registered_paths(names):
        if path.name.casefold() in names:consider(path,"Windows 注册表")
        elif path not in installs:
            installs.add(path)
            for sub in ("","bin","bin64","UV4","IDE/bin","eclipse","common/bin","quartus/bin64","STM32CubeIDE"):
                try:
                    with os.scandir(path/sub) as listing:
                        for item in listing:
                            if item.name.casefold() in names:consider(Path(item.path),"安装记录")
                except OSError:pass
    for folder in os.getenv("PATH","").split(os.pathsep):
        base=Path(os.path.expandvars(folder.strip('" ')))
        if not local_path(base):continue
        for name,key in names.items():
            if key not in found:consider(base/name,"系统 PATH")
    result={}
    for key in {**catalog,**custom}:
        t=dict(catalog[key] if key in catalog else custom[key])
        path,source=found.get(key,("",""))
        t.pop("paths",None)
        t.update(path=path,source=source,custom=key in custom,stale=key in custom and source!="手动指定",
                 kinds=domains.tool_kinds(t),matches=[k for k in groups if domains.fits(t,k)])
        result[key]=t
    return result

def usable(tool,platform):
    return not tool["platforms"] or not platform or platform=="other" or platform in tool["platforms"]

def workspace(s):
    path=Path(text(s,480))
    require(path.is_absolute() and path.is_dir(),"请手动选择一个已存在的产品文件夹")
    path=path.resolve(strict=True)
    require(path.parent!=path and path!=ROOT.parent and ROOT.parent not in path.parents,"请为产品选择独立文件夹，不能使用磁盘根目录或软件安装目录")
    return path

def inside(root,p):
    root=Path(root).resolve()
    file=Path(p).resolve()
    require(file.is_relative_to(root) and file!=root,"文件必须在当前产品工作区内")
    return file

def newdir(base,name):
    root=workspace(str(base))
    folder=inside(root,root/name)
    folder.mkdir(exist_ok=True,parents=True)
    target=inside(root,folder/(time.strftime("%Y%m%d-%H%M%S")+"-"+uuid.uuid4().hex[:6]))
    target.mkdir()
    return target

def manifest(p):
    import design, quality
    report=dict(project=p["title"],platform=p.get("platform"),secondary=p.get("secondary",[]),board=p.get("board"),goal=p["goal"],contract=p["contract"],acceptance=p["acceptance"],review=p["nodes"][-1]["result"],modules=[dict(task=n.get("id",f"T{i}"),title=n.get("title",""),role=n["role"],files=n["paths"],module=n.get("module",""),stage=n.get("stage",""),subsystem=n.get("subsystem",""),depends=[k for k in n.get("depends",[]) if k!="plan"]) for i,n in enumerate(p["nodes"]) if n["paths"]])
    report["review"]={k:v for k,v in report["review"].items() if k!="documentation"}
    report["modules_config"]=domains.describe(p)
    report["engineering_modules"]=p.get("modules",[])
    report["delivery_strict"]=bool(p.get("delivery_strict"))
    report["cases"]=p.get("cases",[])
    report["revision"]=quality.fingerprint(p)
    report["toolchain"]=p.get("toolchain",{})
    report["inputs"]={name:__import__("hashlib").sha256(body.encode()).hexdigest() for name,body in quality.files_of(p).items()}
    for group in ("observations","vendor_outputs"):
        report[group]={name:dict(row,items=[{k:v for k,v in i.items() if k!="path"} for i in row["items"]])
                       for name,row in p.get(group,{}).items() if row.get("revision")==report["revision"]}
    report["results"]={k:p["validation"][k] for k in ("runtime","interfaces","sweeps","assemblies","reproduction","implementations","fabrication") if k in p.get("validation",{})}
    report["requirements"]=p.get("requirements",[])
    report["requirements_strict"]=bool(p.get("requirements_strict",False))
    report["interfaces"]=p.get("interfaces",[])
    if p.get("intake"):
        report["intake"]=p["intake"]
        report["diagnostics"]=__import__("project_ops").diagnostics(p)
    report["decisions"]=p.get("decisions",[])
    report["template"]=p.get("template",{}).get("name","")
    report["documents"]=[dict(path=design.DOCUMENTS[k]["path"],template=v["name"]) for k,v in design.selected(p).items()]
    report["skills"]={n["id"]:n["used_skills"] for n in p["nodes"] if "used_skills" in n}
    report["removed_scope"]=p.get("removed_scope",[])
    report["target"]=quality.target(p)
    report["quality"]=quality.inspect(p)
    report["environment"]=p.get("validation",{}).get("environment",{})
    report["validation"]=p.get("validation",{}).get("checks",[])
    if p.get("required_checks"):
        report["required_checks"]=p["required_checks"]
        report["evidence"]=p.get("validation",{}).get("evidence",{})
        report["source_sha256"]=quality.fingerprint(p)
    if p.get("collaboration"):
        report["handoffs"]=[dict(task=n["id"],edition=n.get("edition"),inputs=n["receipt"]["inputs"],
                                reads=n["receipt"]["reads"],files=n["receipt"]["files"],
                                bindings=n["receipt"].get("bindings",[])) for n in p["nodes"] if n.get("receipt")]
    report["repair_rounds"]=p.get("repair",{}).get("round",0)
    if p.get("builds"):
        report["builds"]={k:dict(source=v["source"],revision=v["revision"],tool=v["tool"],tool_version=v.get("tool_version",""),
                                  files={Path(i["path"]).name:i["digest"] for i in v["items"]}) for k,v in quality.module_builds(p).items()}
    if p.get("build"):
        report["build"]=dict(source=p["build"]["source"],revision=p["build"].get("revision"),
                              tool=p["build"].get("tool",""),tool_version=p["build"].get("tool_version",""),
                              files={Path(i["path"]).name:i["digest"] for i in p["build"]["items"]})
    return report

def publish(p):
    import design, quality
    artifacts=quality.artifact_files(p)
    root=workspace(p["workspace"])
    docs=design.outputs(p) if p["nodes"][-1].get("id")=="review" and p["nodes"][-1].get("result") else {}
    out=newdir(root,("Deliveries/" if quality.inspect(p)["can_accept"] else "Drafts/")+p["id"][:8])
    for n in p["nodes"]:
        for f in (n.get("result") or {}).get("files",[]):
            file=inside(out,out/safe_path(f["path"]))
            file.parent.mkdir(exist_ok=True,parents=True)
            with file.open("x",encoding="utf-8",newline="") as dest:dest.write(f["content"])
    for path,body in docs.items():
        file=inside(out,out/path)
        file.parent.mkdir(exist_ok=True,parents=True)
        with file.open("x",encoding="utf-8",newline="\n") as dest:dest.write(body)
    report=manifest(p)
    for path,raw in artifacts.items():
        dst=inside(out,out/path)
        dst.parent.mkdir(exist_ok=True,parents=True)
        with dst.open("xb") as handle:handle.write(raw)
    with (out/".rosette-report.json").open("x",encoding="utf-8") as dest:json.dump(report,dest,ensure_ascii=False,indent=2)
    return str(out)

def extension(f):return f.name.lower().rsplit(".",1)[-1]
def read_file(file):
    ext=extension(file)
    require(file.is_file(),"文件不存在")
    info=f"{file.name}  ·  {file.stat().st_size:,} B\n"
    if ext in ("epro","epro2","3mf","slx","fcstd") and zipfile.is_zipfile(file):
        require(file.stat().st_size<100_000_000,"文件太大，请使用原软件查看")
        with zipfile.ZipFile(file) as z:
            return info+f"归档目录，共 {len(z.filelist)} 项。未解压。\n"+"\n".join(z.namelist()[:180])[:9000]
    if ext not in "json eprj3 esch2 epcb2 esch epcb ioc uvprojx uvproj cproject project xml ewp obj sdf al net v sv vhd md txt h c py cpp hpp dxf csv cir kicad_sch kicad_pcb kicad_pro xpr gprj cst sdc vh svh vhdl ino m rs js css html ts qsf qpf".split():
        return info+"二进制或专有格式。请使用对应软件查看。"
    with file.open("rb") as stream: raw=stream.read(2_000_001)
    if b"\x00" in raw[:4096] and not raw.startswith((b"\xff\xfe",b"\xfe\xff")):return info+"二进制格式，请在原软件内打开。"
    try:s=raw.decode("utf-16" if raw[:2] in (b"\xff\xfe",b"\xfe\xff") else "utf-8-sig")
    except UnicodeError:s=raw.decode("gb18030","replace")
    if ext=="gprj":
        # A Gowin project can contain a simple DOCTYPE. Only display text, never resolve references.
        device=re.search(r"<Device\b[^>]{0,600}>[^<]{0,100}",s,re.I)
        refs=re.findall(r'<File\b[^>]{0,600}?\bpath="([^"]{1,260})"',s,re.I)
        info+="高云 FPGA 工程 · "+str(len(refs))+" 个文件引用（预览范围）\n"
        if device:info+=device[0]+"\n"
        info+="\n".join(refs[:24])+"\n\n"
    if ext=="ioc":
        info+="\n".join(x for x in s.splitlines() if x.startswith(("Mcu.Name=","Mcu.CPN=","Mcu.Package=","ProjectManager.TargetToolchain=")) or ".Signal=" in x)[:2000]+"\n"
    if ext in ("uvprojx","uvproj","xml","project","cproject"):
        info+="\n".join(re.findall(r"<(?:TargetName|Device|name|board|device|family)[^>]*>[^<]{1,130}",s)[:12])+"\n"
    if ext=="eprj3":
        try:
            obj=json.loads(s)["profile"]
            info+="专业版文件夹工程 · {} 个原理图页，{} 个 PCB\n".format(len(obj.get("sheets",{})),len(obj.get("pcbs",{})))
            info+="、".join(str(i.get("title","")) for i in list(obj.get("sheets",{}).values())[:30])[:500]+"\n"
        except (ValueError,TypeError,KeyError,AttributeError):pass
    if ext in ("esch2","epcb2"):
        from eda_pro import read_records
        try:
            signals=[str(v.get("value","")) for h,v in read_records(s) if h.get("type")=="ATTR" and v and v.get("key")=="NET"]
            if signals:info+="源文件中的网络标号（含历史记录）\n"+"、".join(signals[:35])[:1200]+"\n"
        except (ValueError,TypeError,AttributeError):pass
    if ext=="json":
        try:
            obj=json.loads(s)
            if isinstance(obj,dict) and "shape" in obj:
                info+=f"EDA 图元数 {len(obj['shape'])}\n"
        except ValueError:pass
    return info+s[:16000]+("\n…仅显示开头" if len(s)>16000 else "")

def fix_generated_project(file):
    """Normalize CubeMX 6 absolute-path duplication only for a newly generated project."""
    doc=ET.parse(file)
    changed=False
    for groups in doc.findall(".//Groups"):
        seen=set()
        for group in list(groups):
            files=group.find("Files")
            if files is None:continue
            for item in list(files):
                tag=item.find("FilePath")
                if tag is None or not tag.text:continue
                v=tag.text.replace("\\","/")
                if re.match(r"^\.\./[A-Za-z]:/",v):
                    actual=inside(file.parent.parent,v[3:])
                    require(actual.is_file(),"生成的引用不存在")
                    v=tag.text=os.path.relpath(actual,file.parent).replace("\\","/")
                    changed=True
                if v.casefold() in seen:
                    files.remove(item);changed=True
                seen.add(v.casefold())
            if not list(files):groups.remove(group)
    if changed:doc.write(file,encoding="utf-8",xml_declaration=True)
    return changed

def build_keil(exe,project,root):
    require(exe and Path(exe).is_file(),"请先绑定 Keil µVision")
    require(extension(project) in ("uvprojx","uvproj"),"请选择 Keil 工程文件")
    require(project.stat().st_size<6_000_000,"工程描述文件过大")
    raw=project.read_bytes()
    require(b"<!DOCTYPE" not in raw.upper(),"不支持包含 DTD 的工程")
    doc=ET.fromstring(raw)
    for action in ("BeforeMake","AfterMake","BeforeCompile"):
        for stage in doc.iter(action):
            for index in ("1","2"):
                require(not (stage.findtext("RunUserProg"+index)=="1" and (stage.findtext("UserProg"+index+"Name") or "").strip()),"此工程有外部构建命令，请在 Keil 内人工检查后构建")
    folder=newdir(root,"ToolRuns/Keil")
    log=folder/"build.log"
    code=subprocess.run([exe,"-b",str(project),"-o",str(log)],cwd=project.parent,creationflags=HIDDEN,timeout=300).returncode
    raw=log.read_bytes() if log.exists() else b""
    result=raw.decode("gb18030","replace")
    passed=code in (0,1) and bool(re.search(r"\b0 Error\(s\)",result)) and "Target not created" not in result
    return ("构建成功" if passed else "未确认构建成功")+f" · 返回码 {code}\n{log}\n"+result[-2500:]

def cube(exe,root,part,name,keil=None,*,token=None,return_project=False,configuration=None):
    require(exe and Path(exe).is_file(),"请先绑定 STM32CubeMX")
    require(re.fullmatch(r"STM32[A-Za-z0-9]+",part) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,31}",name),"请填写完整 MCU 型号与英文工程名")
    db=Path(exe).parent/"db/mcu/families.xml"
    require(db.exists(),"未找到 CubeMX 芯片库")
    candidates=[m.attrib["RefName"] for m in ET.parse(db).iter() if m.get("RefName","").casefold()==part.casefold()]
    require(candidates,"本机芯片库没有该 RefName。示例 STM32F103C8Tx，请核对封装和后缀")
    dest=newdir(root,"ToolRuns/CubeMX")
    require(all(ch not in dest.as_posix() for ch in '"\r\n'),"工程路径无效")
    commands=(configuration or {}).get("_commands",[])
    require(all(re.fullmatch(r"set (?:mode|pin|ip parameters) [A-Za-z0-9_]+ [A-Za-z0-9_]+(?: [0-9]+)?",s) for s in commands),"CubeMX 指令不受支持")
    script=dest/"project.txt"
    script.write_text('\n'.join(["load "+candidates[0],"waitclock 5",'set mode SYS "Serial Wire"',*commands,"project name "+name,'project toolchain "MDK-ARM V5"','project path "'+dest.as_posix()+'"',"SetStructure Basic",'SetCopyLibrary "copy all"',"project generate","exit",""]),encoding="utf-8")
    log=dest/"cubemx.log"
    with log.open("wb") as output:
        proc=subprocess.Popen([exe,"-q",str(script)],cwd=dest,stdout=output,stderr=subprocess.STDOUT,creationflags=HIDDEN)
        import runner
        end=time.monotonic()+300
        try:
            # The Windows launcher exits before the Java generator.
            while b"Bye bye" not in log.read_bytes()[-1800:]:
                require(proc.poll() in (None,0),"CubeMX 启动失败，请查看 "+str(log))
                require(time.monotonic()<end,"等待 CubeMX 超时，请查看 "+str(log))
                if token is None:time.sleep(.5)
                else:require(not token.wait(.5),"已停止")
            require(proc.wait(timeout=15)==0,"CubeMX 返回错误，请查看 "+str(log))
        finally:runner.stop_process(proc)
    project=dest/name/"MDK-ARM"/(name+".uvprojx")
    require(project.is_file() and (dest/name/(name+".ioc")).exists() and any((dest/name/src/"main.c").exists() for src in ("Src","Core/Src")),"未生成完整工程，请检查固件包与日志 "+str(log))
    fix_generated_project(project)
    if return_project:return project
    return "已生成 MCU 基线工程（未配置板级外设）\n"+str(project)+("\n"+build_keil(keil,project,root) if keil else "")

def make_dxf(root,w,h,d,s):
    import math
    require(all(math.isfinite(v) and 0<v<5000 for v in (w,h,d,s)) and d/2<s and 2*s+d<min(w,h),"孔径或边距超出板框")
    out=newdir(root,"ToolRuns/Mechanical")/"outline.dxf"
    lines=[0,"SECTION",2,"HEADER",9,"$ACADVER",1,"AC1009",0,"ENDSEC",0,"SECTION",2,"ENTITIES"]
    pts=[(0,0),(w,0),(w,h),(0,h),(0,0)]
    for (x,y),(a,b) in zip(pts,pts[1:]):lines.extend([0,"LINE",8,"OUTLINE",10,x,20,y,11,a,21,b])
    for x in (s,w-s):
        for y in (s,h-s):lines.extend([0,"CIRCLE",8,"MOUNT",10,x,20,y,40,d/2])
    lines.extend([0,"ENDSEC",0,"EOF"])
    out.write_text("\n".join(map(str,lines))+"\n",encoding="ascii")
    return "已生成 DXF 板框和 4 个安装孔。导入时选择毫米。\n"+str(out)

def make_eda(root,signals,pro=None,verify=False):
    names=[x.strip() for x in signals.splitlines() if x.strip()]
    require(1<=len(names)<=35 and all(re.fullmatch(r"[\w+./ -]{1,40}",x) for x in names),"每行一个信号名，共 1 至 35 项，请勿包含控制字符")
    shapes=[]
    if pro is not None:
        from eda_pro import write_signals,validate
        require(pro,"请绑定支持文件夹工程的嘉立创 EDA 专业版客户端")
        folder=newdir(root,"ToolRuns/Hardware")
        index,page=write_signals(folder,names)
        try:
            report,code=validate(pro,page)
            (folder/"validation.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
            value=report.get("value") or {}
            checks=value.get("summary",{})
            require(code==0 and report.get("ok") is True and value.get("ok") is True and checks.get("error")==0,"图页未通过校验，请查看 validation.json")
        except (ValueError,OSError,subprocess.TimeoutExpired) as e:
            raise ValueError("已写入草稿，但未确认格式通过。"+str(e)+"\n"+str(folder)) from None
        note=""
        if verify:
            from eda_pro import readback
            try:
                result=readback(pro,index,names)
                (folder/"readback.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
                note="\n已在独立编辑器中回读副本，全部导线坐标及网络名一致。"
            except (ValueError,TypeError,KeyError,OSError,subprocess.TimeoutExpired) as e:
                note="\n编辑器回读未通过，请打开工程复核。"+str(e)[:150]
        return ("已生成专业版信号草图，含 "+str(len(names))+" 组导线。\n"+str(index)+
                "\n图页格式检查 · 0 错误，{} 警告，{} 提示。".format(checks.get("warning",0),checks.get("info",0))+
                "\n已核对工程索引、图页和导线引用。"+note+"\n未放置器件或生成 PCB，仍需电气复核。")
    for i,key in enumerate(names):
        y=70+i*20
        shapes.extend([f"W~100 {y} 350 {y}~#008800~1~0~none~gge{3*i+1}~0",f"N~100~{y}~0~#0000ff~{key}~gge{3*i+2}~start~104~{y-4}~Times New Roman~9pt~0"])
    data=dict(head=dict(docType="1",editorVersion="6.5.51",c_para={},x="0",y="0"),canvas="CA~1000~900~#FFFFFF~yes~#CCCCCC~5~1000~900~line~5~pixel~5~0~0",shape=shapes,wire=[],BBox=dict(x=90,y=45,width=320,height=len(names)*20+35),colors={})
    out=newdir(root,"ToolRuns/Hardware")/"signals.json"
    out.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    require(len(json.loads(out.read_text(encoding="utf-8"))["shape"])==2*len(names),"图元检查失败")
    return "已生成 EasyEDA 标准版 JSON 草图，含 "+str(len(names))+" 组导线与网络标号。需在 EDA 中导入复核，未生成专业版原生工程。\n"+str(out)
