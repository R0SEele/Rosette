"""Shared classifications for project modules, selection controls and tool matching."""
from team import require, text

# Each type has its own second-level choices. The third field is free text.
def area(name,icon,roles,label,hint,options):
    return dict(name=name,icon=icon,roles=roles.split(),label=label,hint=hint,options=options,order=list(options))

TYPES={
 "general":area("通用工程","layers-3","","方向","按目标自动规划",{"other":"不限定"}),
 "mcu":area("MCU · 微控制器","cpu","firmware","芯片系列或开发板","填写芯片或开发板型号",{
    "mcu":"系列待定","stm32":"ST · STM32","ra":"瑞萨 · RA","rx":"瑞萨 · RX","rl78":"瑞萨 · RL78",
    "esp":"乐鑫 · ESP32","rp":"树莓派 · RP 系列","gd32":"兆易创新 · GD32","nrf":"Nordic · nRF",
    "imxrt":"NXP · i.MX RT","avr":"Microchip · AVR","arduino":"Arduino 开发板","mcu_custom":"其他 MCU"}),
 "fpga":area("FPGA · 可编程逻辑","layout-grid","fpga","器件系列","填写器件或开发板型号",{
    "fpga":"系列待定","amd7":"AMD/Xilinx · 7 系列","ultrascale":"AMD/Xilinx · UltraScale",
    "zynq":"AMD/Xilinx · Zynq","cyclone":"Altera · Cyclone","arria":"Altera · Arria",
    "anlogic":"安路 · EG / ELF","gowin":"高云 · GW 系列","lattice":"Lattice · ECP / iCE","fpga_custom":"其他 FPGA"}),
 "soc":area("MPU / SoC · 主控","hard-drive","robot software firmware","处理器或主板系列","填写主板或处理器型号",{
    "soc":"系列待定","rk":"瑞芯微 · RK 系列","rpi":"树莓派 · Pi 系列","jetson":"NVIDIA · Jetson",
    "imx":"NXP · i.MX","allwinner":"全志 · A / T 系列","x86":"x86 工控主机","soc_custom":"其他主控"}),
 "circuit":area("电子硬件 · 电路与 PCB","git-fork","hardware","设计方向","填写板卡或模块名称",{
    "circuit":"综合电路设计","schematic":"原理图","pcb":"PCB 布局布线","power":"电源设计","signal":"信号与接口"}),
 "cad":area("机械结构 · CAD","box","mechanical","设计方向","填写部件或装配名称",{
    "cad":"综合结构设计","parts":"零件建模","assembly":"装配与干涉","drawing":"工程图","fabrication":"加工与制造"}),
 "apps":area("软件开发","code-xml","software frontend backend qa","应用类型","填写技术栈或运行环境",{
    "apps":"通用软件","desktop":"桌面应用","frontend":"Web 前端","backend":"后端服务","mobile":"移动应用","cli":"命令行工具"}),
 "robotics":area("机器人与自动化","bot","robot software","研发方向","填写系统或设备名称",{
    "robotics":"系统集成","ros2":"ROS 2","motion":"运动控制","navigation":"定位与导航","vision":"机器视觉"}),
 "sim":area("仿真与验证","activity","simulation qa","验证类型","填写仿真对象或测试环境",{
    "sim":"综合仿真","circuit_sim":"电路仿真","model_sim":"系统建模","test":"测试与验证"}),
}
FAMILIES={k:name for spec in TYPES.values() for k,name in spec["options"].items()}
KINDS={k:group for group,spec in TYPES.items() for k in spec["options"]}
HARDWARE={"mcu","fpga","soc"}

def modules_for(data):
    if data.get("modules"):return data["modules"]
    # Read old primary/secondary fields without rewriting the stored project.
    keys=list(dict.fromkeys([data.get("platform") or "other",*data.get("secondary",[])]))
    return [dict(kind=KINDS.get(k,"general"),family=k if k in KINDS else "other",
                 model=data.get("board","") if i==0 else "") for i,k in enumerate(keys)]

def normalize(data):
    incoming=data.get("modules")
    if incoming is None:
        extra=data.get("secondary",[])
        require(data.get("platform","other") in FAMILIES and isinstance(extra,list) and
                all(isinstance(k,str) and k in FAMILIES for k in extra),"请选择有效的工程类型和系列")
        incoming=modules_for(data)
    require(isinstance(incoming,list) and 0<len(incoming)<=12,"一个项目可设置 1 至 12 个模块")
    modules=[]
    for row in incoming:
        require(isinstance(row,dict),"模块配置无效")
        kind,family=row.get("kind"),row.get("family")
        require(isinstance(kind,str) and kind in TYPES and isinstance(family,str) and
                family in TYPES[kind]["options"],"工程类型与系列不匹配，请重新选择")
        model=text(row.get("model",""),120,True)
        unit=dict(kind=kind,family=family,model=model)
        require(not any(all(m[k]==v for k,v in unit.items()) for m in modules),"有重复模块，请填写不同型号或名称")
        for key in ("route","tool","target"):
            value=text(row.get(key,""),100,True)
            if value:unit[key]=value
        if "target" in unit:
            import delivery
            delivery.validate_target(unit,unit["target"])
        modules.append(unit)
    if len(modules)>1 and any(m["kind"]=="general" for m in modules):
        require(data.get("modules") is None,"请先为通用工程选择具体类型，再添加其他模块")
    data.update(modules=modules,platform=modules[0]["family"],board=modules[0]["model"],
                secondary=list(dict.fromkeys(m["family"] for m in modules[1:] if m["family"]!=modules[0]["family"])))
    return modules

def describe(data):
    return [dict(type=TYPES[m["kind"]]["name"],direction=FAMILIES[m["family"]],model=m["model"],route=m.get("route",""),tool=m.get("tool",""))
            for m in modules_for(data)]

def tool_kinds(tool):
    keys=[k for k in tool["platforms"] if k in KINDS and k!="other"]
    if keys:return list(dict.fromkeys(KINDS[k] for k in keys))
    return [k for k,v in TYPES.items() if set(v["roles"]).intersection(tool["roles"])]

def fits(tool,family):
    kind=KINDS.get(family,"general")
    if kind=="general":return True
    if kind not in tool_kinds(tool):return False
    keys=tool["platforms"]
    return not keys or keys==["other"] or family in keys or kind in keys or (family==kind and kind in HARDWARE)
