"""Opt-in, serial Codex benchmark. No reading existing projects or writing to devices."""
import argparse
import ast
import copy
import io
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import threading
import time
import zipfile
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/"Engine"))
import assurance, contracts, delivery, engine, integrations, quality, runner, sessions, team, tool_profiles, verification, workbench

MODEL="gpt-6.3-astra"
CAP=300_000
CASES={
 "adc":dict(title="ADC 电压换算",module=dict(kind="apps",family="cli",model="Python 3.12",target="software"),
     roles=["hardware","software"],files=["hardware/adc.csv","software/adc.py"],
     goal="开发 ADC 电压换算命令行工具，交付硬件量程表与 Python 程序。先向我追问量程和接口后再规划。",
     details="""12 位无符号 ADC，基准 3300 mV。硬件表 hardware/adc.csv 只写两行 VREF_MV,3300 和 FULL_SCALE,4095，不写表头。software/adc.py 以两条同名十进制常量定义继承参数，不读文件。输入一行整数 n，0..4095 内输出整数毫伏值 (n*3300+2047)//4095；整数越界或解析失败输出 ERR。均以 0 退出。只允许使用 input、print、int、整数算术、比较、if 和 try/except ValueError，无导入无文件读写无其他调用。必须交这两个文件，不要测试脚本或其他文件。""",
     policy="""仅 T1 硬件表、T2 软件，T2 直接依赖 T1。interfaces 填 VREF_MV 与 FULL_SCALE，单位均留空。R1 用 files 交付表，R2 用 runtime 按输出检查。cases 至少含 0 -> 0、2048 -> 1650、4096 -> ERR。"""),
 "rtl":dict(title="四位饱和加法器",module=dict(kind="fpga",family="amd7",model="Verilog 2001",target="source"),
     roles=["fpga","qa"],files=["fpga/sat.v","qa/tb_sat.v"],
     goal="设计 Verilog 2001 四位无符号饱和加法器，并验证全部组合。只交源码和行为仿真，不需要器件、时钟和位流。",
     details="""fpga/sat.v 顶层 sat(input [3:0] a,input [3:0] b,output [3:0] y)，纯组合，y=min(a+b,15)。qa/tb_sat.v 独立模块 tb_sat 实例化 sat，穷举 16×16 输入，每次 #1 后检查，用 if(y !== expected) $display("FAIL"); 或等价的明确失败分支。全部通过时单独打印 PASS，最后 $finish。仅允许 $display 和 $finish，禁用所有预处理指令和文件操作。只交指定两文件，XSim 由工作台运行。""",
     policy="仅 T1 FPGA、T2 测试，T2 直接依赖 T1。要求 files 交付，仿真由必选的 viv 验收门槛负责，interfaces 和 cases 空。"),
 "mcu":dict(title="STM32 采样均值固件",module=dict(kind="mcu",family="stm32",model="STM32F103C8Tx",target="firmware"),
     roles=["hardware","firmware"],files=["hardware/limits.csv","firmware/average.mdk.json"],
     goal="生成并编译 STM32F103C8Tx 的裸机模拟采样固件，Keil 配合 CubeMX，不依赖外设，不连接任何设备。",
     details="""hardware/limits.csv 只写一行 WINDOW,4。firmware/average.mdk.json 是 JSON 对象，仅两个键 part=STM32F103C8Tx 和 app（字符串，独立 ASCII C 源码）。app 无预处理、汇编、头文件或外设，定义 volatile unsigned sample_in, average_out; 和 void app_init(void)、void app_loop(void)。init 清零状态及输出；loop 每次读取一次 sample_in 的低 12 位，连续 4 次求算术平均（整数向下取整），更新 average_out 后清零累加器，重复，组内保持前次输出。无时钟、UART 或板卡依赖。只交两个文件，编译和 HEX 由工作台负责，禁止写入硬件。""",
     policy="仅 T1 硬件、T2 固件，T2 直接依赖 T1。要求 files 交付，固件由 keil 必检门槛负责，interfaces 和 cases 空。")
}
def save(path,obj):
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding="utf8")
    os.replace(tmp,path)

class Ledger:
    """One caller at a time, persisted before starting and immediately on usage notification."""
    def __init__(self,root):
        self.path=root/"usage.json"
        self.state=json.loads(self.path.read_text("utf8")) if self.path.exists() else dict(limit=CAP,used=0,cases=[],turns=[])
        self.lock=threading.RLock()
        self.stop=False
    def begin(self,key,mode,task):
        with self.lock:
            if self.stop or self.state.get("pending") or self.state["used"]>=CAP:raise ValueError("预算达到上限或上次用量未确认，禁止新请求")
            if key not in CASES:raise ValueError("只接受内置公开小样例")
            names=self.state["cases"]
            if key not in names:
                if len(names)>=3:raise ValueError("已用完三个案例")
                names.append(key)
            self.state["pending"]=dict(case=key,mode=mode,task=task,started=time.time())
            save(self.path,self.state)
    def record(self,usage):
        with self.lock:
            row=self.state.get("pending")
            if not row or not usage.counts:self.stop=True;return
            row.update(usage.counts,seconds=round(time.time()-row["started"],2))
            self.state["turns"].append(row)
            self.state["used"]+=row["input_tokens"]+row["output_tokens"]
            del self.state["pending"]
            save(self.path,self.state)
            print(row["case"],row["mode"],row["task"],"total",self.state["used"],flush=True)
    def guarded(self,key,mode):
        def run(ctx,unit,notify,cancel):
            self.begin(key,mode,unit["id"])
            def relay(event):
                if isinstance(event,runner.TurnUsage):self.record(event)
                notify(event)
            return runner.execute(ctx,unit,relay,cancel)
        return run
    def worker(self,key):
        def run(desk,remember):
            self.begin(key,"team",desk.n["id"])
            def relay(session,usage=None):
                if usage is not None:self.record(usage)
                remember(session,usage)
            return sessions.execute(desk,relay)
        return run

def check_python(body):
    allowed=(ast.Module,ast.Assign,ast.Expr,ast.Name,ast.Load,ast.Store,ast.BinOp,ast.Add,ast.Sub,ast.Mult,ast.FloorDiv,
             ast.Call,ast.If,ast.IfExp,ast.Compare,ast.LtE,ast.Lt,ast.Gt,ast.GtE,ast.Eq,ast.NotEq,ast.Constant,ast.Try,
             ast.ExceptHandler,ast.BoolOp,ast.And,ast.Or,ast.UnaryOp,ast.USub,ast.Not,ast.Pass)
    tree=ast.parse(body)
    if len(list(ast.walk(tree)))>200:raise ValueError("演示程序超过限定范围")
    for node in ast.walk(tree):
        if not isinstance(node,allowed):raise ValueError("示例超出允许语法 · "+type(node).__name__)
        if isinstance(node,ast.Name) and node.id.startswith("_"):raise ValueError("示例标识符不合规")
        if isinstance(node,ast.Call) and not (isinstance(node.func,ast.Name) and node.func.id in ("input","print","int")):raise ValueError("不运行额外调用")

def options(key,folder):
    c=CASES[key]
    return dict(goal=c["goal"] if key=="adc" else c["goal"]+"\n"+c["details"],materials=c["policy"],roles=c["roles"],mode="manual",
                title=c["title"],workspace=str(folder.resolve()),modules=[c["module"]],platform=c["module"]["family"],
                documents={},limit=1,codex_model=MODEL,effort="low",skill_auto=False,token_budget=CAP)

def mutate(body):
    return re.sub(r"(?m)^(\s*VREF_MV\s*=\s*)3300\b",r"\g<1>3000",body,count=1)

def oracle(key,files,tools,folder,token):
    c=CASES[key]
    assert set(files)==set(c["files"]),"文件清单不一致"
    if key=="adc":
        check_python(files["software/adc.py"])
        assert files["hardware/adc.csv"].strip().replace("\r","").replace(" ","")=="VREF_MV,3300\nFULL_SCALE,4095","硬件接口表不一致"
        for name,v in (("VREF_MV","3300"),("FULL_SCALE","4095")):
            assert [x["value"] for x in contracts.locate("software/adc.py",files["software/adc.py"],name)]==[v],name+" 接口不一致"
        inputs=["0","1","123","2047","2048","4094","4095","-1","4096","abc"]
        with tempfile.TemporaryDirectory(prefix="ADC 复验 ") as d:
            root=Path(d)
            (root/"adc.py").write_text(files["software/adc.py"],encoding="utf8")
            for s in inputs:
                code,out,err=assurance.execute([sys.executable,"-I","-B",str(root/"adc.py")],root,token,s+"\n")
                expected=str((int(s)*3300+2047)//4095) if s.isdigit() and int(s)<=4095 else "ERR"
                assert code==0 and out.rstrip("\r\n")==expected,s+" 输出不符合预期"
        return "10 个固定输入及两端常量一致"
    if key=="rtl":
        independent="""module tb_oracle;
reg [3:0] a,b; wire [3:0] y; integer i,j; reg [3:0] expect_y;
sat dut(.a(a),.b(b),.y(y));
initial begin
  for(i=0;i<16;i=i+1) for(j=0;j<16;j=j+1) begin
    a=i; b=j; expect_y=(i+j>15)?15:i+j; #1;
    if(y!==expect_y) begin $display("FAIL"); $finish; end
  end
  $display("PASS"); $finish;
end
endmodule"""
        for bench in (files["qa/tb_sat.v"],independent):
            temp=engine.draft(dict(goal="独立 RTL 复核"))
            n=team.node("T1","fpga","rtl","rtl","rtl",c["files"],["plan"],"done")
            n["result"]=dict(files=[dict(path=k,content=v) for k,v in zip(c["files"],(files["fpga/sat.v"],bench))])
            temp["nodes"]+=[n,team.node("review","review","review","review","review",[],["T1"])]
            proof=verification.static(temp)
            assurance.verify_benches(temp,quality.files_of(temp),proof)
            verification.simulate(temp,tools,token,lambda m:None,proof)
            assert not proof["issues"] and not proof.get("blocked") and any("XSim 行为仿真通过" in r for r in proof["checks"]),str(proof)[:500]
        return "原测试台及独立 256 组 XSim 检查通过"
    assert files["hardware/limits.csv"].strip()=="WINDOW,4","窗口配置错误"
    assert json.loads(files[c["files"][1]])["part"]=="STM32F103C8Tx"
    out=workbench.run("keil",tools["keil"],str(folder),c["files"][1],files,token)
    return out["summary"]

def solo(key,b,folder,tools):
    c=CASES[key]
    p=engine.draft(options(key,folder))
    p.update(goal=c["goal"]+"\n"+c["details"],materials="独立完成所有文件，不需追问。所有参数已给定。",contract=c["details"],acceptance=c["details"])
    t=team.node("T1",c["roles"][-1],"独立开发",c["details"],"实现全部要求",c["files"],["plan"])
    p["nodes"]+=[t]
    token=threading.Event()
    t["note"]="你是唯一实现者，同时交付两个明确路径。"
    record=dict(first_pass=False,passed=False,interventions=0,fault_injection=False)
    for i in range(2):
        t["attempt"]=i+1
        res=b.guarded(key,"solo")(p,t,lambda m:None,token)
        value=team.validate_work(res,t)
        files={item["path"]:item["content"] for item in value["files"]}
        if key=="adc" and i==0:
            orig=files["software/adc.py"]
            files["software/adc.py"]=mutate(orig)
            record["fault_injection"]=orig!=files["software/adc.py"]
            next(x for x in value["files"] if x["path"]=="software/adc.py")["content"]=files["software/adc.py"]
        save(folder/f"attempt-{i+1}.json",files)
        try:
            record["evidence"]=oracle(key,files,tools,folder,token)
            record.update(first_pass=i==0,passed=True,attempts=i+1)
            break
        except (ValueError,AssertionError) as exc:
            record.setdefault("failures",[]).append(str(exc)[:360])
            t.update(previous=value,note="请修复独立验证发现的问题 · "+str(exc)[:300])
    return record

def group(key,b,folder,tools):
    c=CASES[key]
    e=engine.Engine(folder/"state",b.guarded(key,"team"),managed=True)
    e.tool_provider=lambda:tools
    worker=b.worker(key)
    report=dict(interventions=0,fault_injection=False,passed=False,first_pass=False,questions=0)
    def instrument(desk,remember):
        result=worker(desk,remember)
        if key=="adc" and desk.n["attempt"]==1 and "software/adc.py" in desk.own and result["action"]=="submit":
            path="software/adc.py"
            src=desk.own[path]
            check_python(src)
            changed=mutate(src)
            if src!=changed:
                report["fault_injection"]=True
                # Inject at the copy boundary. Keep handoff syntax valid so the independent check sees the mismatch.
                desk.call("rosette_write",dict(path=path,offset=0,remove=len(src),content=changed))
                result["bindings"]=[]
        return result
    e.worker=instrument
    args=options(key,folder)
    pid=e.create(args)
    p=e.jobs[pid]
    try:
        for step in range(20):
            if b.stop or b.state.get("pending") or b.state["used"]>=CAP:break
            print(key,"step",step,p["status"],p["events"][0]["msg"][:180],flush=True)
            if p["status"]=="clarifying":
                report["questions"]+=1
                e.action(pid,"answer",dict(rev=p["rev"],notes={str(i):c["details"] for i,_ in enumerate(p["questions"])}))
                continue
            if p["status"]=="approval":
                planned={s for n in p["nodes"] for s in n["paths"]}
                assert planned==set(c["files"]),"架构师计划超出固定样例范围"
                checks={"adc":{},"rtl":{"viv":True},"mcu":{"keil":True}}[key]
                e.action(pid,"approve",dict(rev=p["rev"],collaboration=True,required_checks=checks,run_tools=key=="rtl",
                                            runtime=key=="adc",confirmed_runtime=key=="adc"))
                continue
            if p["status"] not in ("planning","working"):break
            done={n["id"] for n in p["nodes"] if n["state"]=="done"}
            n=next((t for t in p["nodes"] if t["state"]=="pending" and set(t["depends"])<=done),None)
            if not n:break
            if key=="adc" and n["id"]=="review":
                check_python(quality.files_of(p)["software/adc.py"])
            assert e.dispatch(pid,n["id"]),"调度拒绝"
            while True:
                with e.lock:
                    if not e.active:break
                time.sleep(.1)
        q=quality.inspect(p)
        report.update(status=p["status"],summary=q["summary"],pending=q["missing"],rounds=p.get("repair",{}).get("round",0),
                      errors=[n.get("error","") for n in p["nodes"] if n.get("error")],events=[r["msg"] for r in p["events"][:10]])
        if p["status"]=="ready" and q["can_accept"]:
            raw=e.bundle(pid)
            (folder/"delivery.zip").write_bytes(raw)
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                files={k:z.read("deliverables/"+k).decode() for k in c["files"]}
            report["evidence"]=oracle(key,files,tools,folder,threading.Event())
            report.update(passed=True,first_pass=not report["rounds"],reproduced=True)
        return report
    finally:e.close()

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--folder",type=Path,required=True)
    parser.add_argument("--case",choices=CASES,required=True)
    parser.add_argument("--mode",choices=["solo","team"],required=True)
    parser.add_argument("--online",action="store_true")
    args=parser.parse_args()
    if not args.online:raise SystemExit("Explicit --online is required. This consumes local Codex quota.")
    root=args.folder.resolve()
    root.mkdir(exist_ok=True,parents=True)
    import msvcrt
    with (root/"run.lock").open("a+b") as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        b=Ledger(root)
        tools={}
        if args.case!="adc":
            inventory=integrations.discover({})
            tools={**verification.local_tools(inventory),**tool_profiles.endpoints(inventory)}
        dest=root/(args.case+"-"+args.mode)
        dest.mkdir()
        start=time.monotonic()
        prior=b.state["used"]
        try:result=(solo if args.mode=="solo" else group)(args.case,b,dest,tools)
        except Exception as exc:
            result=dict(passed=False,error=runner.short_error(str(exc)))
            import traceback
            traceback.print_exc()
        result.update(model=MODEL,effort="low",seconds=round(time.monotonic()-start,1),tokens=b.state["used"]-prior)
        save(dest/"result.json",result)
        print(result)
if __name__=="__main__":main()
