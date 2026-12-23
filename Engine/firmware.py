"""Audited CubeMX + MDK inputs. Only projects generated in this job are compiled."""
import hashlib
import json
import re
import shutil
import struct
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from adapters import check, InputError, execute, hex_size, save
from team import require
import probes

def parse_spec(body,files,generate_only=False):
    try:data=json.loads(body)
    except ValueError:raise InputError("固件配置需为 JSON") from None
    common={"part","pins","clock_hz","basis","baud","rtos"}
    check(isinstance(data,dict) and set(data)<=(common if generate_only else common|{"app","sources"}),"固件输入包含未知配置")
    part=data.get("part")
    check(isinstance(part,str) and re.fullmatch(r"STM32[A-Za-z0-9]{5,30}",part),"需要 CubeMX 完整芯片 RefName")
    pins=data.get("pins",{})
    check(isinstance(pins,dict) and len(pins)<=36,"请指定引脚与信号对应表")
    if pins:
        basis=data.get("basis")
        check(isinstance(basis,str) and basis in files and basis.lower().endswith((".csv",".json",".ioc")),"请提供本轮硬件引脚表路径 basis")
        import contracts
        for pin,signal in pins.items():
            check(isinstance(pin,str) and re.fullmatch(r"P[A-K](?:[0-9]|1[0-5])",pin) and pin not in ("PA13","PA14"),"请核对管脚并为 SWD 保留 PA13、PA14")
            check(isinstance(signal,str) and re.fullmatch(r"(?:GPIO_(?:Input|Output)|U(?:S)?ART[1-8]_(?:TX|RX)|ADC[1-3]_IN(?:[0-9]|1[0-5])|I2C[1-4]_(?:SCL|SDA))",signal),"暂不支持的管脚功能 · "+pin)
            cells=contracts.locate(basis,files[basis],pin)
            if not cells:cells=contracts.locate(basis,files[basis],pin+".Signal")
            check(cells and all(v["value"]==signal for v in cells),pin+" 和硬件引脚表不一致")
    commands=[]
    signals=list(pins.values())
    baud=data.get("baud",115200)
    check(type(baud) is int and 110<=baud<=3000000,"请核对串口速率")
    if "clock_hz" in data:check(type(data["clock_hz"]) is int and data["clock_hz"]==8000000,
                               "当前受控路线为内部 8 MHz HSI；其它时钟树请先在 CubeMX 中配置并单独验证。")
    for instance in sorted(set(s.split("_")[0] for s in signals if not s.startswith("GPIO"))):
        configured=[s for s in signals if s.startswith(instance+"_")]
        if "ART" in instance or instance.startswith("I2C"):
            pair=("SCL","SDA") if instance.startswith("I2C") else ("TX","RX")
            check(sorted(configured)==sorted(instance+"_"+s for s in pair),instance+" 需指定一组不重复的 "+"/".join(pair))
            commands.append("set mode "+instance+(" I2C" if pair[0]=="SCL" else " Asynchronous"))
            if pair[0]=="TX":commands.append(f"set ip parameters {instance} BaudRate {baud}")
        else:
            check(len(configured)==1,"单个 ADC 仅支持一个常规采样通道")
            commands.append("set mode "+instance+" "+configured[0].split("_")[1])
    commands+=[f"set pin {pin} {signal}" for pin,signal in pins.items()]
    check(data.get("rtos","bare")=="bare",
          "已验证的自动固件路线为裸机。当前 STM32CubeMX 6.18 命令行未可靠生成 CMSIS-RTOS v2 工程，请先在 CubeMX 图形界面配置并构建 RTOS 工程，再人工关联原厂构建记录。")
    if not generate_only:
        check(("app" in data) != ("sources" in data),"请指定 app 或 sources 其中之一")
        if "app" in data:
            from adapters import isolated_source
            isolated_source(data["app"])
            source=data["app"]
        else:
            paths=data["sources"]
            check(isinstance(paths,list) and 1<=len(paths)<=40 and all(isinstance(p,str) and p in files and p.lower().endswith((".c",".h")) for p in paths)
                  and len(set(paths))==len(paths),"请列出属于本轮工程的 .c 和 .h 文件")
            mapping={p:"unit"+str(i)+Path(p).suffix.lower() for i,p in enumerate(paths)}
            app={}
            for path in paths:
                code=files[path]
                check(len(code)<=160000 and probes.safe_c(code) and not re.search(r"__attribute__|__declspec|__builtin_|incbin|#\s*(?:pragma|line)\b",code,re.I),"应用源码含不支持的预处理、汇编或外部引用")
                # The only vendor header is injected by the adapter.
                code=re.sub(r'(?m)^\s*#\s*include\s*["<]main.h[">][ \t]*$',"",code)
                try:code=probes.prepare(path,{path:code},mapping)
                except ValueError as err:raise InputError(str(err)) from None
                app[mapping[path]]=('#include "main.h"\n' if path.lower().endswith(".c") else "")+code
            data["_app"]=app
            data["_mapping"]=mapping
            source="\n".join(code for name,code in app.items() if name.endswith(".c"))
        for fn in ("app_init","app_loop"):
            check(re.search(r"\bvoid\s+"+fn+r"\s*\(\s*(?:void)?\s*\)\s*\{",source),"缺少 void "+fn+"(void) 函数体")
    data["_commands"]=commands
    return data

def inspect_generated(data,project):
    root=project.parent.parent
    ioc=(root/"Board.ioc").read_text("utf8")
    props=dict(s.split("=",1) for s in ioc.splitlines() if "=" in s)
    check(props.get("Mcu.UserName","").casefold()==data["part"].casefold(),"生成器件与订购型号不符")
    main=next(f for f in (root/"Src/main.c",root/"Core/Src/main.c") if f.is_file())
    source=main.read_text("utf8")
    check((props.get("SYS.Debug")=="Serial Wire" or ("SWDIO" in props.get("PA13.Signal","") and "SWCLK" in props.get("PA14.Signal","")))
          and not re.search(r"(?m)^\s*__HAL_AFIO_REMAP_SWJ_DISABLE\s*\(",source),"SWD 调试接口未保留")
    for pin,signal in data.get("pins",{}).items():
        check(props.get(pin+".Signal")==signal,pin+" 未生成期望的 "+signal+"，请核对器件复用关系")
        instance=signal.split("_")[0]
        if "ART" in instance:
            handle="huart"+instance[-1]
            check(re.search(handle+r"\.Init\.BaudRate\s*=\s*"+str(data.get("baud",115200))+r"\s*;",source) and
                  f"HAL_UART_Init(&{handle})" in source and f"{handle}.Init.Mode = UART_MODE_TX_RX" in source,"串口模式或速率不一致")
        if instance.startswith("ADC"):
            check(f"HAL_ADC_Init(&hadc{instance[-1]})" in source and re.search(r"\bADC_CHANNEL_"+signal.split("_IN")[-1]+r"\b",source),"ADC 采样通道未正确生成")
        if instance.startswith("I2C"):check(f"HAL_I2C_Init(&hi2c{instance[-1]})" in source,"I2C 未初始化")
    hz=props.get("RCC.SYSCLKFreq_VALUE") or props.get("RCC.SYSCLKFreq_Value") or props.get("RCC.HCLKFreq_Value")
    if not hz and "RCC_SYSCLKSOURCE_HSI" in source and props.get("Mcu.Family")=="STM32F1":hz="8000000"
    if "clock_hz" in data:check(str(data["clock_hz"])==hz,"时钟与当前 CubeMX 默认时钟树不符，需先调整原厂配置")
    data["_board"]={"part":data["part"],"package":props.get("Mcu.Package"),"pins":data.get("pins",{}),"clock_hz":hz,
                    "cube":props.get("MxCube.Version"),"library":props.get("ProjectManager.FirmwarePackage"),"rtos":"bare"}
    return main

def integrate(data,project,main):
    doc=ET.parse(project)
    app=data.get("app")
    if not app:
        app="void app_init(void);\nvoid app_loop(void);"
        directory=project.parent.parent/"App"
        directory.mkdir()
        for name,body in data["_app"].items():save(directory/name,body)
        for groups in doc.iter("Groups"):
            group=ET.SubElement(groups,"Group")
            ET.SubElement(group,"GroupName").text="Rosette Application"
            entries=ET.SubElement(group,"Files")
            for name in data["_app"]:
                item=ET.SubElement(entries,"File")
                ET.SubElement(item,"FileName").text=name
                ET.SubElement(item,"FileType").text="1" if name.endswith(".c") else "5"
                ET.SubElement(item,"FilePath").text="../App/"+name
    source=main.read_text("utf8")
    def insert(source,tag,code):
        marker="/* USER CODE BEGIN "+tag+" */"
        require(source.count(marker)==1,"CubeMX 模板缺少应用接口 "+tag)
        return source.replace(marker,marker+"\n"+code)
    source=insert(source,"0",app)
    source=insert(insert(source,"2","app_init();"),"3","app_loop();")
    save(main,source)
    for stage in ("BeforeMake","BeforeCompile","AfterMake"):
        for item in doc.iter(stage):
            for field in item:
                if field.tag.startswith("RunUserProg"):field.text="0"
    for item in doc.iter("CreateHexFile"):item.text="1"
    doc.write(project,encoding="utf-8",xml_declaration=True)


def image(raw,report,part):
    total=hex_size(raw)
    check(64<=total<=8*1024**2,"固件程序区过小或超出支持范围")
    memory={}
    base=0
    entry=None
    for line in raw.splitlines():
        b=bytes.fromhex(line[1:].decode())
        n,kind=b[0],b[3]
        offset=int.from_bytes(b[1:3],"big")
        block=b[4:-1]
        if kind==0:
            check(offset+n<=65536,"HEX 记录跨越 64KB 边界")
            for i,value in enumerate(block,base+offset):
                check(i not in memory,"HEX 包含重叠的地址")
                memory[i]=value
        elif kind in (2,4):
            check(n==2 and offset==0,"HEX 地址记录异常")
            base=int.from_bytes(block,"big")<<(4 if kind==2 else 16)
        elif kind==5:
            check(n==4 and offset==0 and entry is None,"HEX 入口记录异常")
            entry=int.from_bytes(block,"big")
        else:check(kind==1 and n==0,"不支持的 HEX 记录")
    def capture(pattern,label):
        found=re.search(pattern,report,re.M|re.I)
        check(found,"MAP 缺少 "+label)
        return [int(x,16) for x in found.groups()]
    flash,loaded,capacity=capture(r"Load Region \S+\s+\(Base: (0x\w+), Size: (0x\w+), Max: (0x\w+)","Flash 布局")
    ram,used,limit=capture(r"Execution Region RW_\S+\s+\(Exec base: (0x\w+), Load base: 0x\w+, Size: (0x\w+), Max: (0x\w+)","RAM 布局")
    address,=capture(r"^\s*__Vectors\s+(0x\w+)","向量表")
    reset,=capture(r"^\s*Reset_Handler\s+(0x\w+)","复位入口")
    start,=capture(r"Image Entry point\s*:\s*(0x\w+)","程序入口")
    check(0<used<=limit and 0<loaded<=capacity and flash==address==min(memory) and max(memory)<flash+loaded and
          loaded<=8*1024**2 and 0x08000000<=flash<0x09000000 and 0x20000000<=ram<0x30000000,"内存越界或存在不支持的多段映像")
    if part.upper().startswith("STM32F103C8"):
        check(capacity<=65536 and limit<=20480,"F103C8 链接容量超出器件规格")
    check(all(i in memory for i in range(flash,flash+8)),"向量表数据不完整")
    binary=bytes(memory.get(i,255) for i in range(flash,max(memory)+1))
    sp,handler=struct.unpack_from("<II",binary)
    check(ram<sp<=ram+limit and sp%8==0,"初始 MSP 未对齐或不在 RAM 范围内")
    check(handler==reset and reset%2==1 and reset-1 in memory and start-1 in memory and start%2==1 and entry in (None,start),"HEX、复位向量与链接入口不一致")
    return binary,dict(part=part,flash_bytes=loaded,flash_capacity=capacity,ram_bytes=used,ram_capacity=limit,
                       vectors=hex(address),msp=hex(sp),reset=hex(reset),entry=hex(start),bin_bytes=len(binary),
                       sha256=hashlib.sha256(binary).hexdigest())

def build(uv,project,folder,part,token):
    require(not list(project.parent.rglob("*.hex")),"生成目录已有固件，已停止构建")
    code,_=execute(Path(uv),["-r",str(project),"-o",str(folder/"build.log")],folder,token,300)
    require((folder/"build.log").exists(),"未收到 µVision 构建日志")
    log=(folder/"build.log").read_bytes().decode("gb18030","replace")
    if re.search(r"(?i)license|not installed|no compiler|not available|cannot locate|not found.*pack",log) and not re.search(r"\b0 Error\(s\)",log):
        raise ValueError("请核对 MDK 工具链、许可和器件包")
    errors=[s for s in log.splitlines() if "error" in s.lower()]
    check(code in (0,1) and re.search(r"\b0 Error\(s\)",log) and "Target not created" not in log,
          "Keil 构建失败 · "+(" ".join(errors[:4]) or log[-350:]))
    def output(ext):
        paths=list(project.parent.rglob("Board."+ext))
        require(len(paths)==1 and paths[0].stat().st_size>52,"缺少本轮唯一的 "+ext.upper())
        return paths[0]
    axf=output("axf")
    (folder/"Board.axf").write_bytes(axf.read_bytes())
    raw=output("hex").read_bytes()
    report=output("map").read_text("utf8",errors="replace")
    binary,info=image(raw,report,part)
    (folder/"Board.hex").write_bytes(raw)
    (folder/"Board.bin").write_bytes(binary)
    save(folder/"Board.map",report.replace(str(folder),"工程"))
    save(folder/"build.log",log.replace(str(folder),"工程"))
    return info

def rebuild(uv,archive,folder,part,expected,token):
    """Only called on the adapter's fresh ZIP while it is private to this job."""
    with tempfile.TemporaryDirectory(prefix="Rosette-rebuild-",ignore_cleanup_errors=True) as tmp:
        root=Path(tmp).resolve()
        with zipfile.ZipFile(archive) as z:
            for item in z.infolist():
                path=(root/item.filename).resolve()
                require(path.is_relative_to(root/"Board"),"归档目录不正确")
                if path.suffix.lower()==".hex":continue
                path.parent.mkdir(exist_ok=True,parents=True)
                with path.open("xb") as dest:dest.write(z.read(item))
        board=root/"Board"
        project=board/"MDK-ARM/Board.uvprojx"
        doc=ET.parse(project)
        for node in doc.iter("FilePath"):
            src=(project.parent/node.text).resolve()
            check(src.is_relative_to(board) and src.is_file(),"工程包缺少相对引用 · "+node.text)
        info=build(uv,project,root,part,token)
        shutil.copyfile(root/"build.log",folder/"rebuild.log")
        check(info["sha256"]==expected["sha256"],"工程独立重建与首轮固件不一致，检查时间戳、路径依赖和库版本")
        return True
