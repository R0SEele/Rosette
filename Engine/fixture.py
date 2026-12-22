"""Deterministic model adapter for --offline-test only."""
def simulate_worker(copy,remember):
    n=copy.n
    for name in copy.owners:copy.call("rosette_read",dict(path=name,offset=0))
    response=simulate(copy.p,n,copy.notify,copy.token)
    decision="按本轮约定交接，等待实物验证。"
    bindings=[]
    for f in response.pop("files"):
        body=f["content"]
        if not f.get("complete",True):body+="\nlost_frames = 0"
        name=f["path"]
        if name=="hardware/ports.csv":
            body="signal,value\nTX,PA9\nbaud,115200\n"
            decision="串口发送引脚 PA9，波特率 115200。"
        if name=="firmware/sample.c" and "hardware/ports.csv" in copy.owners:
            body="#define UART_BAUD 115200\n"
            decision="固件沿用硬件接口表中的串口速率。"
            bindings=[dict(source="hardware/ports.csv",source_line="baud,115200",path=name,
                           line="#define UART_BAUD 115200",value="115200")]
        copy.call("rosette_write",dict(path=name,offset=0,remove=len(copy.own.get(name,"")),content=body))
    return dict(response,action="submit",decision=decision,bindings=bindings)

def simulate(p,n,notify,token):
    if n["id"]=="coordinate":return dict(instructions=[dict(task="T3",fix="增加串口丢帧统计")],additions=[])
    if n["id"]=="consult":return dict(answer="**离线答疑示例**\n\n请先处理审查意见，再检查工程约束和构建记录。")
    if n["id"]=="plan":
        if p["goal"].startswith("想做一台") and not p.get("decisions"):
            return dict(questions=[dict(question="采集固件采用哪种调度方式？",why="单一采样任务适合裸机。若采样、显示和通信并发，建议采用实时系统。",options=["裸机","FreeRTOS","RT-Thread"]),
                dict(question="采样频率与允许误差是多少？",why="用于确定定时器、缓冲区和链路带宽。",options=[])],tasks=[],contract="",acceptance="")
        if p["goal"]=="离线验证高云交付":
            return dict(contract="同步复位，视频时钟域工作。",acceptance="高云工程、约束和位流。",tasks=[
                dict(id="T1",role="fpga",brief="显示逻辑",title="集成视频核心",check="复位和有效区",depends=[],paths=["fpga/top.v"],skills=[])])
        if p.get("mode")=="manual":
            from team import ROLES
            return dict(contract="模块接口由各负责人核对。",acceptance="按任务逐项验证。",tasks=[
                dict(id=f"T{i}",role=r,title=ROLES[r][0]+"交付",brief=ROLES[r][2],check="逐项复核",
                     depends=[] if i<5 else [f"T{i-4}"],paths=[r+".md"],skills=[]) for i,r in enumerate(p["roles"],1)])
        spec=[("hardware","定义采集接口",[],"ports.csv"),("firmware","实现数据采样",["T1"],"sample.c"),("software","编写上位机",["T1"],"monitor.py"),("qa","验证数据链路",["T2","T3"],"verify.py")]
        return dict(contract="采样板与上位机通过串口传输数据，约定帧长和字节序。",acceptance="交付接口文档、固件、上位机及独立验证脚本。",tasks=[
            dict(id=f"T{i}",role=r,title=title,brief=title+"，明确接口、单位与边界条件。",check="核对帧长及异常处理。",depends=d,paths=[path],skills=[]) for i,(r,title,d,path) in enumerate(spec,1)])
    if n["id"]=="review":
        if p["goal"]=="离线验证高云交付" and p["nodes"][1]["attempt"]==1:
            return dict(summary="复位与约束有待检查",passed=False,pending="尚未上板。",
                issues=[dict(task="T1",reason="复位与视频输出接线需要核对。",fix="核对同步复位并增加测试。")])
        import design
        demo={"部署步骤":"先核对采集板接口表与上位机端口配置。此示例仅用于离线演示。",
              "使用步骤":"1. 核对采样配置。\n2. 在上位机选择采集端口。\n3. 启动采样，核对帧序号和时间戳。",
              "故障排查":"如未收到数据，先核对串口号和帧格式。"}
        return dict(summary="离线测试完成",passed=True,issues=[],pending="仅用于离线测试",
                    documentation={k:demo.get(k,"离线示例，待补充实际工程数据。") for k in design.guidance(p)})
    if p["goal"]=="离线验证高云交付":
        if n["id"]=="T1" and n["attempt"]>1:
            assert n["previous"] and "核对同步复位" in n["review_notes"][0]["fix"]
            token.wait(1.5)
        data={".v":"module top(input clk); endmodule" if n["attempt"]==1 else "module top(input clk); reg rst; always @(posedge clk) rst <= 0; endmodule",
              ".gprj":'<Project><Device>GWDEMO123</Device><FileList><File path="top.v"/><File path="pins.cst"/><File path="clock.sdc"/></FileList></Project>',
              ".cst":'IO_LOC "clk" A1;',".sdc":"create_clock -period 20 [get_ports {clk}]"}
        files=[dict(path=k,content=data["."+k.rsplit(".",1)[-1]]) for k in n["paths"]]
    else:files=[dict(path=k,content="# offline test" if k.endswith(".py") else "offline test") for k in n["paths"]]
    if n["id"]=="T3" and p.get("optimizing"):
        if n.get("partial"):
            files[0].update(content="\nlost_frames = 0",offset=len(files[0]["content"]),complete=True)
        else:files[0].update(offset=0,complete=False)
    return dict(summary=n["title"],verification="仅用于离线 UI 验证",risks="",files=files)
