"""Local integration check. Uses only a disposable Codex home and a loopback response fixture.
Run with the desktop development Python from the repository root.
"""
import json, os, sys, tempfile, threading, uuid, time
from pathlib import Path
from http.server import HTTPServer, BaseHTTPRequestHandler
sys.path.insert(0,str(Path.cwd()/"Engine"))
import engine
seen=[]
hw="hardware/ports.csv"
code="firmware/baud.h"
class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        raw=self.rfile.read(int(self.headers.get("Content-Length",0)))
        data=json.loads(raw)
        tools=[i.get("name") for i in data["tools"]]
        assert set(tools)=={"message_user","rosette_write","rosette_read","rosette_check"} or set(tools)=={"rosette_write","rosette_read","rosette_check"}
        seq=len(seen)
        seen.append(self.path)
        key=uuid.uuid4().hex
        self.send_response(200);self.send_header("Content-Type","text/event-stream");self.end_headers()
        def event(kind,**fields):
            packet=json.dumps(dict(type=kind,**fields))
            self.wfile.write(("event: "+kind+"\ndata: "+packet+"\n\n").encode())
        event("response.created",response=dict(id=key))
        def call(name,**args):
            return dict(type="function_call",name="rosette_"+name,call_id="call_"+key,arguments=json.dumps(args))
        def final(**changes):
            ans=dict(action="submit",summary="交接完成",decision="已核对参数",verification="本机读取",risks="仅模拟",target="",path="",reason="",bindings=[],suggestion=dict(action="none",reason="",values=[]))
            ans.update(changes)
            return dict(type="message",role="assistant",id="msg_"+key,content=[dict(type="output_text",text=json.dumps(ans,ensure_ascii=False))])
        trace=[str(i.get("output")) for i in data["input"] if i["type"]=="function_call_output"]
        if seq==0:item=call("write",path=hw,content="TX,PA9\n",offset=0,remove=0)
        elif seq==1:item=final()
        elif seq in (2,6):item=call("read",path=hw,offset=0)
        elif seq==3:
            assert "TX,PA9" in trace[-1] and "115200" not in trace[-1]
            item=final(action="request",target="T1",reason="需要串口速率",path=hw)
        elif seq==4:item=call("write",path=hw,offset=0,remove=7,content="TX,PB6\nbaud,115200\n")
        elif seq==5:item=final(decision="已调整引脚及串口速率")
        elif seq==7:
            assert "115200" in trace[-1] and "PB6" in trace[-1]
            item=call("write",path=code,offset=0,remove=0,content="#define BAUD 115200\n")
        elif seq==8:item=call("check",mode="static")
        elif seq==9:item=final(bindings=[dict(source=hw,source_line="baud,115200",path=code,line="#define BAUD 115200",value="115200")])
        else:raise Exception(seq)
        event("response.output_item.done",output_index=0,item=item)
        event("response.completed",response=dict(id=key,status="completed",usage=dict(input_tokens=100,output_tokens=10,total_tokens=110)))
        self.wfile.flush()
server=HTTPServer(("127.0.0.1",0),Handler)
threading.Thread(target=server.serve_forever,daemon=True).start()
def execute(p,n,notify,token):
    if n["id"]=="plan":
        return dict(contract="UART",acceptance="串口速率",tasks=[dict(id="T1",role="hardware",title="定义",brief="定义信号",check="核对引脚",depends=[],paths=[hw]),dict(id="T2",role="firmware",title="固件",brief="读取引脚",check="核对接口",depends=["T1"],paths=[code])])
    assert n["id"]=="review"
    return dict(passed=True,issues=[],summary="离线复核",pending="待测")
with tempfile.TemporaryDirectory() as tmp:
    os.environ["CODEX_HOME"]=tmp
    for k in list(os.environ):
        if k.startswith("OPENAI_") or k.endswith("_PROXY"):os.environ.pop(k)
    (Path(tmp)/"config.toml").write_text(f'''model = "gpt-5.4"
model_provider = "demo"
[model_providers.demo]
name = "demo"
base_url = "http://127.0.0.1:{server.server_port}/v1"
wire_api = "responses"
request_max_retries = 0
stream_max_retries = 0
''')
    product=Path(tmp).resolve(strict=True)/"work"
    product.mkdir()
    e=engine.Engine(Path(tmp)/"records",execute)
    try:
        pid=e.create(dict(workspace=str(product),goal="测量采集",documents={},codex_model="gpt-5.4"))
        job=e.jobs[pid]
        for i in range(1000):
            with e.lock:
                status,rev=job["status"],job["rev"]
            if status=="approval":e.action(pid,"approve",dict(rev=rev,collaboration=True))
            if status not in ("planning","working","approval"):break
            time.sleep(.04)
        if job['status']!='ready':print(job['events'][:4])
        assert job["status"]=="ready"
        assert job["token_usage"]["input_tokens"]==1000 and job["token_usage"]["output_tokens"]==100
        assert len(seen)==10 and len(job["requests"])==1
        assert job["nodes"][2]["receipt"]["inputs"]=={"T1":2}
        assert job["nodes"][2]["receipt"]["bindings"][0]["value"]=="115200"
        assert job.get("delivery"),job["events"][:4]
        assert (Path(job["delivery"])/code).read_text()=="#define BAUD 115200\n"
        assert not any("原任务会话不可用" in v["msg"] for v in job["events"])
        print("LOCAL CLI LOOPBACK PASS")
    finally:e.close()
server.shutdown()
server.server_close()
