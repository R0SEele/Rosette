"""Single source of truth for the dispatch dialog, project checks and software library."""
from pathlib import Path
import os
import integrations as it

# Suffixes apply to files in the task contract. No model-generated commands or paths.
RECIPES={}
def add(key,title,suffixes,detail,helper="",sample=""):
    RECIPES[key]=dict(title=title,suffixes=suffixes.split(),detail=detail,helper=helper,sample=sample,
                      mode="文件处理" if not helper else "后台执行")

PLATE='{"width":80,"height":50,"hole":3.2,"margin":5,"thickness":3}'
BOARD='{"part":"STM32F103C8Tx"}'
TETRA="v 0 0 0\nv 10 0 0\nv 0 10 0\nv 0 0 10\nf 1 3 2\nf 1 2 4\nf 2 3 4\nf 3 1 4"
NET='{"parts":[["R1","RES40","1K"],["R2","RES40","1K"]],"nets":{"VOUT":["R1.1","R2.2"],"GND":["R1.2","R2.1"]}}'
CIR="* Divider\nV1 vin 0 5\nR1 vin vout 1k\nR2 vout 0 1k\n.end"
RTL='{"family":"EG4","device":"EG4S20BG256","top":"top","source":"module top(input a,output y); assign y=~a; endmodule"}'
C='{"cpu":"cortex-m4","source":"int twice(int x){return x+x;}"}'

add("lc","信号图与图页检查",".signals.txt","每行一个信号名，最多 35 个。生成 EPRJ3 和 ESCH2，调用客户端核对图页格式。需要另做器件、连线与 PCB 设计。","lceda-pro.exe|easyeda-pro.exe","GND\nVCC\nTX\nRX")
add("kicad","原理图 ERC 与 PCB DRC",".kicad_sch .kicad_pcb","用 KiCad CLI 检查独立单页或单板的错误级违规。使用默认规则，不加载外部工程规则。","kicad-cli.exe")
add("ad","PCB 引脚网表",".nets.json","按器件、封装、值和网络生成 Protel 网表，核对器件与引脚归属。需在 Altium 中导入并完成 PCB。","",NET)
add("proteus","转换 Proteus 网表",".nets.json","由 SDFGEN 把器件和网络转换为 ISIS SDF，逐脚核对。不含图形布局和 VSM 仿真。","sdfgen.exe",NET)
add("ult","PCB 板框与孔位",".plate.json","按毫米生成可导入的 DXF 板框，核对孔径、边距和四孔位置。须在 Ultiboard 内确认层与单位。","",PLATE)
add("spice","直流工作点",".cir","独立 RLC、直流电源，地为 0。自动加入 .op，输出原始数据和日志。","ltspice.exe|xviix64.exe",CIR)
add("sw","四孔安装板建模",".plate.json","按毫米生成 SLDPRT。重新打开核对实体、面数和体积。已有 SOLIDWORKS 进程时暂停。","sldworks.exe",PLATE)
add("edraw","三角网格转 STL",".obj","将封闭三角网格转换为 STL 并回读面数，可交给 eDrawings 查看。","",TETRA)
add("acad","DXF 安装图",".plate.json","按毫米生成 R12 DXF 轮廓和四个安装孔。可在 AutoCAD 内继续编辑并另存 DWG。","",PLATE)
add("fc","参数建模和 STEP 导出",".plate.json","使用 FreeCADCmd 生成四孔板和 STEP，核对实体与体积。","freecadcmd.exe",PLATE)
add("bambu","模型转 3MF",".obj","读取仅含 v、f 的封闭三角网格，生成并回读 3MF。不会启动打印机。","bambu-studio.exe",TETRA)
add("mx","生成 STM32 基线工程",".cube.json","按本机芯片库 RefName 生成 IOC、HAL 和 MDK 工程包。默认仅调试接口，可用 pins 管脚表及 basis 依据设置 GPIO、UART、ADC 或 I2C。","stm32cubemx.exe",BOARD)
add("keil","生成工程并编译固件",".mdk.json","由 CubeMX 生成并构建裸机工程。app 填独立 C 源码或用 sources 列出本轮多个 .c/.h 路径，定义 app_init 和 app_loop。可指定 pins（如 PA9 对应 USART1_TX）和依据表 basis、baud、clock_hz。核对 SWD、HEX、BIN、AXF、MAP，独立解压重建，不烧录。FreeRTOS/CMSIS-RTOS v2 目前需在 CubeMX 图形界面另行配置并验证。","uv4.exe",'{"part":"STM32F103C8Tx","app":"volatile unsigned ticks; void app_init(void){ticks=0;} void app_loop(void){ticks++;}"}')
add("cubeide","Arm GCC 编译",".gcc.json","使用 CubeIDE 自带的 Arm GCC 编译独立 C 源码，输出可重定位目标文件。无链接、下载。","arm-none-eabi-gcc.exe",C)
add("ren","瑞萨 RA 目标编译",".ra.json","使用 e² studio 配套的 Arm LLVM 或 GCC 编译独立 C 源码。仅适用于 RA Arm 内核，无链接、下载。","clang.exe|arm-none-eabi-gcc.exe",C)
add("iar","EWP 配置与引用",".ewp","解析构建配置，核对工程中的本地源码引用。不会运行自定义构建步骤。")
add("ard","Arduino 编译",".arduino.json","使用已安装的 AVR 核心编译 Uno、Mega、Leonardo 或 Nano 单文件草图。只编译，不安装库、不上传。","arduino-cli.exe",'{"fqbn":"arduino:avr:uno","source":"void setup(){} void loop(){}"}')
add("vscode","生成 VS Code 工作区",".workspace.txt","每行填写一个交付源码的完整相对路径，按目录生成只包含 folders 的工作区文件。")
add("mat","MATLAB 静态分析",".m","使用 checkcode 返回代码问题，解析错误退回负责人。不会执行工程脚本或 Simulink 模型。","matlab.exe","x = 1:10;\ny = sum(x);")
add("py","Python 与笔记本语法",".py .ipynb","使用内置 Python 核对模块、笔记本代码单元的语法。不执行代码或调用 PyCharm 插件。","","def area(w, h):\n    return w*h")
add("td","创建 TD 工程并检查 RTL",".td.json","指定系列、器件、顶层和独立 Verilog 源码，创建 .al 工程并执行 check_rtl。无布局布线与烧录。","td_commands_prompt.exe",RTL)
add("quartus","Quartus 分析与展开",".quartus.json","指定器件、顶层和独立 Verilog 源码，生成 QPF、QSF 并运行 Analysis & Elaboration。无位流。","quartus_map.exe",'{"device":"EP4CE6F17C8","top":"top","source":"module top(input a,output y); assign y=~a; endmodule"}')
add("esim","工控 I/O 点表核对",".plc.csv","检查输入、输出位地址是否重复，生成按地址排序的 CSV 点表。ESim 工控学习平台需要人工操作。","","address,name\nI0.0,Start\nQ0.0,Run")

# Additional operations share their vendor's installation entry. The dispatch
# contract is distinct so a simulation never grants permission to implement.
EXTRA={"vivimpl":"viv"}
add("vivimpl","Vivado 综合、布线与位流",".vivado.json",
    "给出完整 part、top、sources（本轮 .v/.sv 路径列表）、clock、period_ns 和 ports（name、pin、standard）。仅限独立单时钟设计。7 系列可附 configuration_v，须按原理图核实配置电压。生成 XDC、时序、DRC、资源、复建包与 .bit。不会烧录。","vivado.bat")
EXISTING={
 "multi":("后台执行","原理图与电压仿真","multisim.exe"),
 "arm":("后台执行","Arm C 单文件编译","armclang.exe"),
 "node":("后台执行","JavaScript 语法","node.exe"),
 "viv":("后台执行","XSim 行为仿真","xvlog.bat、xelab.bat、xsim.bat"),
 "gowin":("后台执行","高云工程构建","gw_sh.exe"),
 "imager":("人工操作","核对镜像，人工写卡",""),
 "ssh":("设备检查","已登记主控的连接与状态","ssh.exe"),
 "moba":("设备检查","已登记主控的交互终端","MobaXterm.exe")}
LABELS={k:r["title"] for k,r in RECIPES.items()}

def template():
    base=Path(os.environ.get("PROGRAMDATA","C:/ProgramData"))/"SOLIDWORKS"
    files=sorted(base.glob("SOLIDWORKS */templates/*.prtdot"),reverse=True)
    return next((f for f in files if f.name.lower()=="gb_part.prtdot"),files[0] if files else None)

def separate(key):
    return key in {"kicad","proteus","fc","cubeide","ren","ard","td","quartus"}

def resolve(key,tools):
    recipe=RECIPES[key]
    if not recipe["helper"]:return "internal"
    entry=tools.get(EXTRA.get(key,key),{})
    app=Path(entry.get("path") or "")
    if not app.is_absolute() or not app.is_file() or not it.local_path(app):return ""
    names=recipe["helper"].split("|")
    if entry.get("helper_path") and separate(key):
        exe=Path(entry["helper_path"])
        return str(exe) if it.local_path(exe) and exe.name.lower() in names and exe.is_file() else ""
    if key=="keil" and not resolve("mx",tools):return ""
    if key=="sw" and (not template() or not (it.ROOT/"SolidPlate.exe").is_file()):return ""
    if app.name.lower() in names:exe=app
    else:
        if app.name.lower() not in {Path(s).name.lower() for s in it.catalog[key]["paths"]}:return ""
        dirs=[app.parent]
        if key=="ren":dirs=sorted(app.parent.parent.glob("toolchains/*/*/bin"),reverse=True)
        if key=="cubeide":dirs=sorted(app.parent.glob("plugins/*gnu-tools*/tools/bin"),reverse=True)
        if key=="ard":dirs=[app.parent/"resources/app/lib/backend/resources",app.parent]
        exe=next((d/n for n in names for d in dirs if (d/n).is_file()),None)
    if not exe or key=="mx" and not (exe.parent/"db/mcu/families.xml").is_file():return ""
    return str(exe)

def endpoints(tools):
    paths={k:resolve(k,tools) for k in RECIPES if EXTRA.get(k,k) in tools}
    # Bind both parts of the MDK chain, even if CubeMX is not a separate check.
    if paths.get("keil"):paths["keil"]=(paths["keil"],paths["mx"])
    return {k:v for k,v in paths.items() if v}

def describe(tools,checks):
    profiles={}
    for key,t in tools.items():
        if key in RECIPES:r=RECIPES[key].copy()
        else:
            mode,title,helper=EXISTING.get(key,("人工操作","打开兼容文件",""))
            r=dict(mode=mode,title=title,helper=helper,detail=t["note"],suffixes=[],sample="")
        path=checks.get(key)
        if key in ("ssh","moba") and Path(t.get("path","")).name.lower()==r["helper"].lower():path=t.get("path")
        if key=="keil":r["helper"]+=" + CubeMX 与 MCU 库"
        if key=="mx":r["helper"]+=" + db/mcu/families.xml"
        if key=="sw":r["helper"]+=" + 零件模板与建模组件"
        r["endpoint"]=" + ".join(path) if isinstance(path,tuple) else (path or "")
        if path=="internal":r["endpoint"]="Rosette 内置处理，独立于软件安装状态"
        r["separate"]=separate(key)
        r["override"]=t.get("helper_path","")
        r["ready"]=bool(path)
        r["status"]=r["mode"] if path or r["mode"]=="人工操作" else "需配置"
        if not t.get("path") and path!="internal":r["status"]="未检测"
        profiles[key]=r
    for key,parent in EXTRA.items():
        if parent and parent not in tools:continue
        profile=RECIPES[key].copy()
        ready=bool(checks.get(key))
        profile.update(parent=parent,ready=ready,status=profile["mode"] if ready else "需配置",endpoint=checks.get(key,""))
        profiles[key]=profile
    return profiles

def applicable(key,path):
    return path.lower().endswith(tuple(RECIPES[key]["suffixes"]))

def instruction(key):
    r=RECIPES[key]
    limits=" 独立 C/C++ 输入限 ASCII，不含预处理、外部引用或汇编。" if key in ("ren","cubeide","ard") else ""
    return f"{key} {' / '.join(r['suffixes'])} · {r['detail']}"+limits+(" 格式示例 "+r["sample"] if r["sample"] else "")
