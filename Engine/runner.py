"""Local Codex CLI adapter. No browser-supplied command, path, or shell."""
import json, os, queue, re, shutil, subprocess, tempfile, threading, time, tomllib
from pathlib import Path
from dataclasses import dataclass
from team import prompt, require

APP_VERSION = Path(__file__).with_name("VERSION").read_text(encoding="ascii").strip()
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)

def cli():
    if os.name=="nt":
        npm=shutil.which("codex.cmd")
        if npm:
            arch="arm64" if os.environ.get("PROCESSOR_ARCHITECTURE")=="ARM64" else "x64"
            triple="aarch64" if arch=="arm64" else "x86_64"
            cand=Path(npm).parent/"node_modules"/"@openai"/"codex"/"node_modules"/"@openai"/f"codex-win32-{arch}"/"vendor"/f"{triple}-pc-windows-msvc"/"bin"/"codex.exe"
            if cand.is_file(): return str(cand)
        return shutil.which("codex.exe")
    return shutil.which("codex")

def version():
    try:
        return subprocess.check_output([cli(),"--version"],stderr=subprocess.DEVNULL,timeout=8,creationflags=HIDDEN).decode().strip()[:80]
    except Exception:
        return ""

def flags():
    home=Path(os.environ.get("CODEX_HOME",Path.home()/".codex"))
    path=home/"config.toml"
    config=tomllib.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
    args=["-a","never","--disable","shell_tool","--disable","apps","--disable","plugins","--disable","multi_agent","--disable","multi_agent_v2"]
    for feature in ("hooks","memories","goals","image_generation","view_image","js_repl"):
        args.extend(["--disable",feature])
    args.extend(["-c",'web_search="disabled"'])
    for key in config.get("mcp_servers",{}):
        require(re.fullmatch(r"[\w-]+",key), "发现不兼容的外部工具名称，停止执行")
        args.extend(["-c",f"mcp_servers.{key}.enabled=false"])
    return args

def cli_env():
    return {k:v for k,v in os.environ.items() if k not in ("CODEX_THREAD_ID","CODEX_SESSION_ID","CODEX_CI","CODEX_PERMISSION_PROFILE","CODEX_INTERNAL_ORIGINATOR_OVERRIDE","CODEX_TOOL_CALL_ID","CODEX_MCP_PARENT_PID","CODEX_MCP_PARENT_BINDING","CODEX_APP_TOOLS_PIPE_PATH")}

MODEL_ID=re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/+-]{0,127}")

def model_id(value):
    require(isinstance(value,str) and (value=="" or MODEL_ID.fullmatch(value)),
            "模型 ID 须以英文字母或数字开头，最多 128 位，可包含 . _ : / + -")
    return value

def task_model(p,n):
    return model_id(p.get("role_models",{}).get(n["role"]) or p.get("codex_model",""))

EFFORTS=("none","minimal","low","medium","high","xhigh","max","persistent")
_capabilities={}

def effort_id(value,role=False):
    require(isinstance(value,str) and (value=="" or value in EFFORTS or (role and value=="default")),"未知思考强度")
    return value

def task_effort(p,n):
    override=effort_id(p.get("role_efforts",{}).get(n["role"],""),True)
    if override=="default":return ""
    if override:return override
    if "effort" not in p:return "" if task_model(p,n) else "medium"
    return effort_id(p["effort"])

def capabilities(item):
    values=item.get("supportedReasoningEfforts") or []
    levels=[x.get("reasoningEffort") for x in values if isinstance(x,dict)]
    modes=item.get("inputModalities") or []
    return dict(efforts=[x for x in EFFORTS if x in levels],default=item.get("defaultReasoningEffort",""),
                images="image" in modes if modes else None,primary=bool(item.get("isDefault")))

def short_error(s):
    s=re.sub(r"https?://\S+|[\w.\-]{24,}|(?i:bearer)\s+\S+","[隐藏]",s)
    s=re.sub(r"\x1b\[[0-9;]*m","",s)
    return s.strip()[:280]

def stop_process(proc):
    if proc.poll() is None:
        if os.name=="nt":
            try: subprocess.run(["taskkill.exe","/PID",str(proc.pid),"/T","/F"],timeout=6,creationflags=HIDDEN,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            except (OSError,subprocess.TimeoutExpired): pass
        if proc.poll() is None: proc.kill()
    proc.wait(timeout=10)

def list_models(timeout=8,*,details=False):
    global _capabilities
    """Ask the local CLI for its visible slugs. Never start a thread or turn in Codex."""
    exe=cli()
    require(exe,"未检测到本机 Codex CLI")
    with tempfile.TemporaryDirectory(prefix="Rosette-models-") as folder:
        proc=subprocess.Popen([exe,*flags(),"app-server","--listen","stdio://"],
                              cwd=folder,env=cli_env(),creationflags=HIDDEN,
                              stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
        messages=queue.Queue()
        def read():
            try:
                for line in proc.stdout:
                    try:msg=json.loads(line)
                    except ValueError:continue
                    if isinstance(msg,dict) and "id" in msg:messages.put(msg)
            finally:messages.put(None)
        reader=threading.Thread(target=read,daemon=True)
        reader.start()
        deadline=time.monotonic()+timeout
        def rpc(method,params,request_id=None):
            message=dict(method=method,params=params)
            if request_id is not None:message["id"]=request_id
            proc.stdin.write((json.dumps(message)+"\n").encode())
            proc.stdin.flush()
            while request_id is not None:
                try:reply=messages.get(timeout=max(0,deadline-time.monotonic()))
                except queue.Empty:raise ValueError("读取模型列表超时") from None
                require(reply is not None,"Codex 未返回模型列表")
                if reply.get("id")!=request_id:continue
                require(isinstance(reply.get("result"),dict),"本机 Codex 暂时无法列出模型")
                return reply["result"]
        try:
            rpc("initialize",dict(clientInfo=dict(name="rosette",title="Rosette",version=APP_VERSION)),1)
            rpc("initialized",{})
            models={}
            params=dict(limit=100,includeHidden=False)
            for i in range(2,12):
                result=rpc("model/list",params,i)
                require(isinstance(result.get("data"),list),"无法识别模型列表")
                for item in result["data"]:
                    if not isinstance(item,dict) or item.get("hidden"):continue
                    slug=item.get("model") or item.get("id")
                    if isinstance(slug,str) and MODEL_ID.fullmatch(slug):models[slug]=capabilities(item)
                cursor=result.get("nextCursor")
                if not cursor:break
                require(isinstance(cursor,str) and cursor!=params.get("cursor"),"无效的模型列表分页")
                params["cursor"]=cursor
            require(models,"本机 Codex 未列出可选模型")
            # A configured local model can differ from the catalog's recommended model.
            config=Path(os.environ.get("CODEX_HOME",Path.home()/".codex"))/"config.toml"
            configured=tomllib.loads(config.read_text(encoding="utf-8-sig")).get("model") if config.exists() else None
            if isinstance(configured,str) and configured:
                for key,info in models.items():info["primary"]=key==configured
            _capabilities=models
            return dict(models=list(models),capabilities=models) if details else list(models)
        finally:
            try:proc.stdin.close()
            except OSError:pass
            try:proc.wait(timeout=.5)
            except subprocess.TimeoutExpired:stop_process(proc)
            reader.join(timeout=1)
            proc.stdout.close()

@dataclass(frozen=True)
class TurnUsage:
    # Subtotals (cached input, reasoning output) belong to their parent totals.
    counts: dict

    @classmethod
    def read(cls,raw):
        def valid(key):
            return type(raw.get(key)) is int and 0<=raw[key]<=2**53-1
        if not isinstance(raw,dict) or not all(valid(k) for k in ("input_tokens","output_tokens")):
            return cls({})
        counts={k:raw[k] for k in ("input_tokens","output_tokens")}
        for key,parent in (("cached_input_tokens","input_tokens"),("reasoning_output_tokens","output_tokens")):
            if valid(key) and raw[key]<=raw[parent]:counts[key]=raw[key]
        return cls(counts)

    def add_to(self,project):
        total=project.setdefault("token_usage",{"legacy":True})
        key="turns" if self.counts else "missing"
        total[key]=total.get(key,0)+1
        for field,value in self.counts.items():
            total[field]=total.get(field,0)+value
            if field in ("cached_input_tokens","reasoning_output_tokens"):
                total[field+"_reports"]=total.get(field+"_reports",0)+1
        if self.counts:return f"已返回结果，正在校验 · 输出 {self.counts['output_tokens']} tokens"
        return "已返回结果，正在校验"

def execute(p, n, notify, cancel):
    body, schema=prompt(p,n)
    exe=cli()
    require(exe,"未找到本机 Codex CLI，请先安装并配置")
    with tempfile.TemporaryDirectory(prefix="Rosette-") as d:
        folder=Path(d)
        (folder/"schema.json").write_text(json.dumps(schema),encoding="utf-8")
        model=task_model(p,n)
        effort=task_effort(p,n)
        info=_capabilities.get(model,{}) if model else next((m for m in _capabilities.values() if m["primary"]),{})
        require(not effort or not info.get("efforts") or effort in info["efforts"],"模型不支持所选思考强度，请在模型设置中调整后继续")
        command=[exe,*flags()]
        if effort:command+=["-c",f'model_reasoning_effort="{effort}"']
        command+=["exec"]
        if model:command+=["--model",model]
        images=p.get("_images",[]) if n["role"]=="lead" else []
        if images:
            require(info.get("images") is not False,"架构师的模型不支持图片，请切换到支持图片的模型后继续")
            for seq,pixels in enumerate(images,1):
                path=folder/f"answer-{seq}.png"
                path.write_bytes(pixels)
                command+=["--image",str(path)]
        command+=["--ephemeral","--skip-git-repo-check","--json","-s","read-only","--output-schema",str(folder/"schema.json"),"-o",str(folder/"result.txt"),"-"]
        proc=subprocess.Popen(command,cwd=d,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,env=cli_env(),creationflags=HIDDEN)
        events=queue.Queue()
        def pipe():
            try:
                for line in proc.stdout: events.put(line.decode("utf-8","replace").strip())
            finally: events.put(None)
        def feed():
            try:
                with proc.stdin: proc.stdin.write(body.encode("utf-8"))
            except (OSError,ValueError): pass
        threading.Thread(target=pipe,daemon=True).start()
        threading.Thread(target=feed,daemon=True).start()
        error=tail=""
        reported=False
        started=time.monotonic()
        try:
            while True:
                require(not cancel.is_set(),"已停止")
                require(time.monotonic()-started<1200,"本次执行超过 20 分钟，已停止，可重试")
                try: line=events.get(timeout=.3)
                except queue.Empty: continue
                if line is None: break
                try: e=json.loads(line)
                except ValueError:
                    if "error" in line.lower(): tail=short_error(line)
                    continue
                if not isinstance(e,dict): continue
                kind=e.get("type")
                if kind=="turn.started": notify("已接收任务，正在处理")
                # Each ephemeral exec runs a single turn. Ignore replayed terminal events.
                if kind=="turn.completed" and not reported:
                    reported=True
                    notify(TurnUsage.read(e.get("usage")))
                if kind in ("error","turn.failed"):
                    error=short_error(str(e.get("message") or (e.get("error") or {}).get("message","")))
                if kind=="item.started" and e.get("item",{}).get("type") in ("command_execution","mcp_tool_call","collab_tool_call"):
                    raise ValueError("检测到当前任务范围外的工具请求，已停止")
            proc.wait(timeout=10)
        finally:
            stop_process(proc)
            proc.stdout.close()
        result=folder/"result.txt"
        problem=error or tail or "Codex 未返回结果。请检查本机模型配置、额度与网络。"
        if images:problem="请确认架构师模型支持图片。"+problem
        if model:problem="请核对所选模型和账户权限。"+problem
        require(proc.returncode==0 and result.is_file(),problem)
        raw=result.read_text(encoding="utf-8-sig").strip()
        raw=re.sub(r"^"+chr(96)*3+r"(?:json)?\s*|\s*"+chr(96)*3+"$","",raw)
        try: return json.loads(raw)
        except ValueError: raise ValueError("Codex 未返回有效的结构化结果，请重试") from None
