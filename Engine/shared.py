"""Versioned handoffs. Only Rosette publishes shared files. Workers edit private copies."""
import hashlib, json, re, tempfile, uuid
from pathlib import Path

import repair
from team import require, safe_path, text, obj, arr, S, WORK

def digest(body):
    return hashlib.sha256(body.encode("utf8")).hexdigest()

def parents(p,n):
    need=set(n["depends"])
    for task in reversed(p["nodes"]):
        if task["id"] in need:need.update(task["depends"])
    return [task for task in p["nodes"] if task["paths"] and task["id"] in need]

def versions(p,n):
    sources=parents(p,n)
    require(all(t["state"]=="done" and t.get("result") for t in sources),"前置任务尚未提交")
    return {t["id"]:t["edition"] for t in sources}

def dependencies(p,edits):
    """Allow explicit additional edges without silently removing planned prerequisites."""
    workers=p["nodes"][1:-1]
    earlier=set()
    result={}
    require(isinstance(edits,dict) and set(edits)<={t["id"] for t in workers},"未知的协作任务")
    for t in workers:
        extra=edits.get(t["id"],[])
        require(isinstance(extra,list) and all(isinstance(k,str) and k in earlier for k in extra),
                "只能补充排在本任务之前的依赖")
        result[t["id"]]=list(dict.fromkeys(k for k in t["depends"]+extra if k!="plan")) or ["plan"]
        earlier.add(t["id"])
    return result

def update_edges(p,edges):
    for task in p["nodes"][1:-1]:task["depends"]=edges[task["id"]]
    used={k for deps in edges.values() for k in deps}
    p["nodes"][-1]["depends"]=[k for k in edges if k not in used]

def directory(p):
    from integrations import workspace
    base=workspace(p["workspace"])
    require(str(base)==p["workspace"] and re.fullmatch("[0-9a-f]{16}",p["id"]),"工作区已变更，请重新指定")
    for key in ("RosetteProjects",p["id"]):
        base=base/key
        require(not base.is_symlink() and not base.is_junction(),"共享工程文件夹不能重定向")
        base.mkdir(exist_ok=True)
        require(base.resolve(strict=True)==base,"共享工程目录已变更")
    return base

def locate(root,name):
    dest=root
    for part in safe_path(name).split("/"):
        dest=dest/part
        require(not dest.is_symlink() and not dest.is_junction(),"工程文件路径不能重定向")
    require(dest.resolve()==dest and dest.is_relative_to(root),"文件路径已变化")
    return dest

def put(root,name,body):
    path=locate(root,name)
    path.parent.mkdir(exist_ok=True,parents=True)
    with path.open("xb") as stream:stream.write(body.encode("utf8"))

def read(root,name,sha):
    path=locate(root,name)
    require(path.is_file() and path.stat().st_size<=640000 and path.stat().st_nlink==1,"交接文件缺失或被替换 · "+name)
    raw=path.read_bytes()
    require(hashlib.sha256(raw).hexdigest()==sha,"交接文件已被外部修改 · "+name+"，继续执行可从记录重建")
    return raw.decode("utf8")

def snapshot(p):
    """Stage a complete tree, then rename. A crash can only leave an unreferenced tree."""
    root=directory(p)
    seq=p.get("share_seq",0)+1
    name=f"V{seq:04d}-{uuid.uuid4().hex[:10]}"
    index={}
    with tempfile.TemporaryDirectory(prefix=".new-",dir=root) as tmp:
        stage=Path(tmp)
        for t in p["nodes"]:
            if not t["paths"] or t["state"]!="done":continue
            for f in t["result"]["files"]:
                path=f["path"]
                require(path in t["paths"] and (path.startswith(t["role"]+"/") or path in p.get("intake",{}).get("digests",{})),"工程文件归属不一致")
                put(stage,path,f["content"])
                index[path]=dict(task=t["id"],edition=t.get("edition",1),sha256=digest(f["content"]))
        put(stage,"Rosette.json",json.dumps(dict(version=seq,files=index),ensure_ascii=False,indent=2))
        stage.rename(root/name)
    for t in p["nodes"]:
        if t["paths"] and t["state"]=="done":t.setdefault("edition",1)
    p.update(share_seq=seq,shared=dict(folder=name,path=str(root/name),count=len(index)))

def source(p):
    name=p["shared"]["folder"]
    require(re.fullmatch(r"V[0-9]{4,}-[a-f0-9]{10}",name),"共享版本无效")
    folder=directory(p)/name
    require(folder.is_dir() and not folder.is_symlink() and not folder.is_junction()
            and folder.resolve(strict=True)==folder,"找不到共享版本，继续执行可重新生成")
    return folder

def validate_snapshot(p,tasks):
    root=source(p)
    for t in tasks:
        for f in t["result"]["files"]:
            yield f["path"],read(root,f["path"],digest(f["content"])),t

def audit(p):
    workers=p["nodes"][1:-1]
    for t in workers:
        if t.get("receipt"):
            require(t["receipt"]["inputs"]==versions(p,t),"依赖版本已变化，请重新派工")
    return sum(1 for _ in validate_snapshot(p,workers))

def compare(files,items,reads,own):
    """Confirm literal interface values against both cited lines. No semantic inference."""
    require(isinstance(items,list) and len(items)<=24,"每项任务最多核对 24 个接口值")
    result=[]
    for item in items:
        source,path=item["source"],item["path"]
        require(source in reads and path in own,"接口依据须来自已读取的前置文件及本人文件")
        value=text(item["value"],80)
        require(not any(c in value for c in "\r\n"),"接口值不能跨行")
        boundary=r"[0-9.]" if re.fullmatch(r"[0-9]+(?:\.[0-9]+)?",value) else "[a-zA-Z0-9]"
        pattern=re.compile(r"(?<!"+boundary+")"+re.escape(value)+r"(?!"+boundary+")")
        pair=dict(source=source,path=path,value=value)
        for field,name in (("source_line",source),("line",path)):
            quote=text(item[field],360)
            offsets=[m.start() for m in pattern.finditer(quote)]
            require(offsets and not any(x in quote for x in "\r\n") and
                    any(pattern.match(files[name],m.start()+i) for m in re.finditer(re.escape(quote),files[name]) for i in offsets),
                    f"接口值 {value} 无法在 {name} 的引文中核对，请修正实现或引文")
            pair[field]=quote
        result.append(pair)
    return result

def commit(p,n,result,receipt):
    require(receipt["inputs"]==versions(p,n),"上游版本已变更，拒收过期结果")
    # Re-check the copy currently visible in the shared tree, including parallel commits.
    list(validate_snapshot(p,[t for t in p["nodes"] if t["paths"] and t["state"]=="done"]))
    candidate=dict(n,state="done",result=result,edition=n.get("edition",0)+1)
    view=dict(p,nodes=[candidate if t is n else t for t in p["nodes"]])
    snapshot(view)
    p.update(shared=view["shared"],share_seq=view["share_seq"])
    n.update(edition=candidate["edition"],receipt=dict(receipt,version=p["share_seq"]))
    if receipt.get("decision"):
        p.setdefault("engineering_notes",[]).append(dict(task=n["id"],edition=n["edition"],text=receipt["decision"]))
    for req in p.get("requests",[]):
        if req["to"]==n["id"] and not req.get("answered"):
            req.update(answered=n["edition"],answer=receipt.get("decision") or result["summary"][:600])

class RoundLimit(ValueError):
    pass

def dialogue(p,n,reply,execute,notify,token):
    """Consult without changing upstream files. Resolve recurring disagreements outside the scheduler lock."""
    kind=reply["action"]
    if kind=="depend":return reply
    require(kind in ("request","ask"),"未知的协作动作")
    target=text(reply["target"],10)
    path=text(reply["path"],150)
    why=text(reply["reason"],800)
    require(target in versions(p,n),"只能询问已交接的上游任务")
    owner=next(t for t in parents(p,n) if t["id"]==target)
    require(path in owner["paths"],"协作文件不属于该任务")
    pair=[r for r in p.get("requests",[])[p.get("request_base",0):] if r["from_task"]==n["id"] and r["to"]==target]
    recurring=sum(r["action"]==kind for r in pair)>=(2 if kind=="ask" else 3)
    if not recurring and kind=="request":return reply
    if any(r["action"]=="arbitrate" for r in pair) and recurring:
        raise RoundLimit("架构师协调后仍有分歧，请补充条件 · "+why)
    role="lead" if recurring else owner["role"]
    notify("架构师正在协调接口分歧" if recurring else "正在向 "+target+" 核实接口")
    body=next(f["content"] for f in owner["result"]["files"] if f["path"]==path)
    context=dict(goal=p["goal"],contract=p["contract"],acceptance=p["acceptance"],question=why,
                 task=n["title"],source=path,edition=owner["edition"],history=pair[-5:],
                 content=body[:24000],truncated=len(body)>24000,supplements=p.get("supplements",[])[-4:])
    answer=execute(p,dict(id="clarify_interface",role=role,consult=context,arbitrate=recurring),notify,token)
    if not isinstance(answer,dict) or not answer.get("answer"):
        raise RoundLimit("接口多次往返，修订上限 3 次，请补充条件 · "+why)
    value=text(answer["answer"],800)
    if answer.get("needs"):
        raise RoundLimit(text(answer["needs"],500))
    require(answer.get("revise") in (False,True),"请明确是否需要修改上游")
    return dict(action="arbitrate" if recurring else "ask",target=target,path=path,reason=why,
                answer=value,revise=answer["revise"] is True)

def request(p,n,reply):
    """Requests only travel to earlier tasks. An extra edge never forms a cycle."""
    key=n["id"]
    target=text(reply["target"],10)
    why=text(reply["reason"],800)
    kind=reply["action"]
    require(kind in ("depend","request","ask","arbitrate"),"未知的协作请求")
    edges=dependencies(p,{key:[target]})
    owner=next(t for t in p["nodes"] if t["id"]==target)
    linked=target in versions(p,n)
    require((kind!="depend")==linked,"已有前置文件请提交具体修订要求，未建立依赖时请先补依赖")
    path=text(reply["path"],150)
    require(path in owner["paths"],"请求须指向原作者负责的文件")
    history=p.setdefault("requests",[])
    if kind=="request" and sum(r["action"]=="request" and r["from_task"]==key and r["to"]==target
                               for r in history[p.get("request_base",0):])>=3:
        raise RoundLimit("同一接口已往返 3 次，需补充条件 · "+why)
    record=dict(action=kind,from_task=key,to=target,reason=why,path=path,edition=owner.get("edition",0))
    if kind in ("ask","arbitrate"):
        record["advice"]=text(reply["answer"],800)
        if not reply["revise"]:
            record.update(answered=owner["edition"],answer=record["advice"])
            history.append(record)
            n.update(state="pending",error="",started=None,finished=None)
            return []
        why=record["advice"]
    if kind=="depend":
        update_edges(p,edges)
        if owner["state"]=="done":record["answered"]=owner["edition"]
        dirty=repair.invalidate(p,{key},[])
    else:
        issues=[dict(task=target,reason=f"{key} 请求修订 {path}",fix=why)]
        dirty=repair.invalidate(p,{target},issues)
    history.append(record)
    return dirty

def memory(p):
    return dict(decisions=p.get("engineering_notes",[])[-18:],requests=p.get("requests",[])[-12:])

REPORT=obj(action=S,target=S,path=S,reason=S,decision=S,summary=S,verification=S,risks=S,
           bindings=arr(obj(source=S,source_line=S,path=S,line=S,value=S)),
           suggestion=WORK["properties"]["suggestion"])
INTEGER=dict(type="integer")
def spec(name,description,**args):
    return dict(type="function",name=name,description=description,inputSchema=obj(**args))
TOOLS=[
    spec("rosette_search","在已授权工程副本中按字面值或符号搜索，返回文件、行号、匹配片段与偏移。",query=S),
    spec("rosette_read","读取本轮工程文件。offset 从 0 开始，按 Unicode 字符计，每次最多 12000 字。",path=S,offset=INTEGER),
    spec("rosette_write","只改本人文件。指定字符 offset 及替换字符数 remove。空文件从 0 开始，追加时 offset 等于已有长度，remove 为 0。",path=S,offset=INTEGER,remove=INTEGER,content=S),
    spec("rosette_check","mode 填 static 核对文件，local 运行已选的 Arm C 或 JS 检查，engineering 对本人文件执行派工已选的工程软件操作并返回结果，xsim 运行已授权的独立 Verilog 自检，multisim 运行已授权的本人电路仿真并回读原理图。",mode=S)
]

class Copy:
    """A private, bounded UTF-8 tree. Never resolve arbitrary model paths or execute commands."""
    def __init__(self,p,n,root,checkpoint,notify,token,tools):
        self.p,self.n,self.root=p,n,Path(root).resolve(strict=True)
        self.checkpoint,self.notify,self.token,self.tools=checkpoint,notify,token,tools
        self.inputs=versions(p,n)
        self.files={}
        self.owners={}
        self.reads=set()
        self.excerpts={}
        self.checks=[]
        self.calls=0
        self.simulations=0
        self.circuits=0
        self.probes=0
        for path,body,t in validate_snapshot(p,parents(p,n)):
            self.owners[path]=t["id"]
            self.files[path]=body
        self.own={f["path"]:f["content"] for f in n.get("previous",{}).get("files",[])}
        if n.get("checkpoint",{}).get("inputs")==self.inputs:
            self.own.update(n["checkpoint"]["drafts"])
        require(set(self.own)<=set(n["paths"]) and not set(self.files).intersection(n["paths"]),"草稿归属已变化")
        self.files.update(self.own)
        for path,body in self.files.items():put(self.root,path,body)
        n["_copy"]=dict(inputs=self.inputs,files={k:dict(task=self.owners.get(k,n["id"]),length=len(v),sha256=digest(v))
                                              for k,v in self.files.items()})
    def call(self,name,args):
        self.calls+=1
        require(not self.token.is_set() and self.calls<=200,"本轮已停止或达到工具调用上限")
        require(isinstance(args,dict),"工具参数无效")
        if name=="rosette_check":return self.check(args["mode"])
        if name=="rosette_search":
            keyword=text(args["query"],120)
            hits=[]
            for path,body in self.files.items():
                start=0
                for no,line in enumerate(body.splitlines(keepends=True),1):
                    if keyword.casefold() in line.casefold():
                        hits.append(dict(path=path,line=no,offset=start,text=line[:200].rstrip()))
                        if len(hits)>=60:return dict(matches=hits,truncated=True)
                    start+=len(line)
            return dict(matches=hits,truncated=False)
        path=args["path"]
        offset=args["offset"]
        require(type(offset) is int and 0<=offset<=len(self.files.get(path,"")),"文件位置无效")
        if name=="rosette_read":
            require(path in self.files,"该文件未交接或尚未写入")
            body=read(self.root,path,digest(self.files[path]))
            chunk=body[offset:offset+12000]
            if chunk and path in self.owners:
                self.excerpts.setdefault(path,{})[offset]=chunk
            if chunk and path in self.owners and path not in self.reads:
                self.reads.add(path)
                self.notify("已读取 "+self.owners[path]+" 的 "+path)
            return dict(path=path,content=chunk,next=offset+len(chunk),length=len(body))
        require(name=="rosette_write" and path in self.n["paths"],"只能写入本人负责的文件")
        remove,chunk=args["remove"],args["content"]
        body=self.files.get(path,"")
        require(type(remove) is int and 0<=remove<=len(body)-offset and isinstance(chunk,str) and "\0" not in chunk,"写入范围或文本无效")
        updated=body[:offset]+chunk+body[offset+remove:]
        require(len(updated)<=160000 and sum(map(len,self.own.values()))-len(body)+len(updated)<=360000,"超过单文件 16 万或任务 36 万字符")
        dest=locate(self.root,path)
        if path in self.files:read(self.root,path,digest(body))
        else:require(not dest.exists(),"出现未授权的文件")
        temp=uuid.uuid4().hex+".tmp"
        put(self.root,temp,updated)
        dest.parent.mkdir(exist_ok=True,parents=True)
        (self.root/temp).replace(dest)
        self.own[path]=self.files[path]=updated
        self.checks=[]
        self.checkpoint(dict(inputs=self.inputs,drafts=self.own.copy()))
        return dict(path=path,length=len(updated))
    def check(self,mode):
        import verification
        require(mode in ("static","xsim","local","multisim","engineering"),"仅支持 static、local、xsim、multisim 和 engineering")
        tasks=[*parents(self.p,self.n),dict(self.n,result=dict(files=self.outputs()))]
        project=dict(self.p,nodes=[self.p["nodes"][0],*tasks,self.p["nodes"][-1]],repair={})
        proof=verification.static(project)
        if mode=="multisim":
            import multisim
            settings=self.p.get("required_checks",{}).get("multi",{})
            require(set(settings).intersection(self.n["paths"]) and self.circuits<2,"没有获准运行的本人电路，或本轮已仿真两次")
            self.circuits+=1
            multisim.verify(project,self.tools,self.token,self.notify,proof,owner=self.n)
        if mode=="engineering":
            import workbench
            require(self.probes<3 and set(self.p.get("required_checks",{}))&workbench.OUTPUTS.keys(),"未选择工程软件操作或本轮已检查三次")
            self.probes+=1
            workbench.verify(project,self.tools,self.token,self.notify,proof,owner=self.n)
            require(proof.get("evidence"),"请先写入已获授权的本人输入文件")
        if mode=="local":
            import probes
            require(self.probes<3 and set(self.p.get("required_checks",{}))&{"node","arm"},"未选本机检查或本轮已检查三次")
            self.probes+=1
            probes.run(project,self.tools,self.token,self.notify,proof,partial=True)
        if mode=="xsim":
            require(self.p.get("run_tools") and "viv" in self.tools and self.simulations<2,"未授权 XSim、未安装或本轮已运行两次")
            self.simulations+=1
            verification.simulate(project,self.tools,self.token,self.notify,proof)
        self.checks=list(dict.fromkeys(self.checks+proof["checks"]))
        return dict(checks=self.checks,issues=proof["issues"][:6],blocked=proof.get("blocked",""))
    def outputs(self):
        for path,body in self.files.items():read(self.root,path,digest(body))
        return [dict(path=k,content=self.own[k]) for k in self.n["paths"] if k in self.own]
    def finish(self,report):
        if report["action"] in ("request","depend","ask"):
            if report["action"]!="depend":
                require(report.get("path") in self.reads,"请求修改前请先读取该文件，核对当前参数")
            return report,None
        require(report["action"]=="submit","请提交有效的交接动作")
        missing=set(self.n["depends"])-{"plan"}-{self.owners[k] for k in self.reads}
        require(not missing,"需先读取以下前置任务的真实接口文件 · "+", ".join(sorted(missing)))
        require(set(self.own)==set(self.n["paths"]),"请用 rosette_write 补齐本人文件")
        checked=self.check("static")
        own_errors=[i["reason"] for i in checked["issues"] if i["task"]==self.n["id"]]
        require(not own_errors,"本机检查未通过 · "+" / ".join(own_errors)[:650])
        return dict(report,files=self.outputs()),self.receipt(report)
    def receipt(self,report):
        bindings=compare(self.files,report.get("bindings",[]),self.reads,self.own)
        for link in bindings:
            require(any(link["source_line"] in chunk for chunk in self.excerpts[link["source"]].values()),
                    "请先读取包含引文的上游文件片段 · "+link["source"])
        return dict(inputs=self.inputs,reads=sorted(self.reads),checks=self.checks,
                    bindings=bindings,
                    decision=text(report.get("decision",""),800,True),
                    files=[dict(path=k,owner=v,sha256=digest(self.files[k])) for k,v in self.owners.items()])
