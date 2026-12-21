"""Deterministic model adapter for --offline-test only."""
def simulate(p,n,notify,token):
    if n["id"]=="plan":
        spec=[("hardware","定义采集接口",[],"ports.csv"),("firmware","实现数据采样",["T1"],"sample.c"),("software","编写上位机",["T1"],"monitor.py"),("qa","验证数据链路",["T2","T3"],"verify.py")]
        return dict(contract="采样板与上位机通过串口传输数据，约定帧长和字节序。",acceptance="交付接口文档、固件、上位机及独立验证脚本。",tasks=[
            dict(id=f"T{i}",role=r,title=title,brief=title+"，明确接口、单位与边界条件。",check="核对帧长及异常处理。",depends=d,paths=[path],skills=[]) for i,(r,title,d,path) in enumerate(spec,1)])
    if n["id"]=="review":return dict(summary="离线测试完成",passed=True,issues=[],pending="仅用于离线测试")
    return dict(summary=n["title"],verification="仅用于离线 UI 验证",risks="",files=[dict(path=n["paths"][0],content="offline test")])
