"""Persist only validated, append-only work. Incomplete files are never handoffs."""
import json
from team import require, validate_work, validate_review, text, safe_path

MAX_BATCHES=24

def pending(n):
    saved=n.get("partial",{}).get("files",{})
    return [k for k in n["paths"] if not saved.get(k,{}).get("complete")]

def progress(n):
    state=n["partial"]
    count=len(n["paths"])-len(pending(n))
    chars=sum(len(f["content"]) for f in state["files"].values())
    return f"已保存第 {state['number']} 批 · 完整文件 {count}/{len(n['paths'])} · {chars} 字符"

def collect(data,n):
    """Validate the whole new batch before returning a replacement checkpoint or final result."""
    state=n.get("partial",{})
    saved=dict(state.get("files",{}))
    allowed=pending(n)
    items=data["files"]
    require(isinstance(items,list) and 0<len(items)<=len(allowed),"本批需提交待补清单中的文件")
    paths=[safe_path(f["path"]) for f in items]
    require(paths==[f["path"] for f in items],"本批文件名必须与分工完全一致")
    require(len(set(paths))==len(items) and set(paths)<=set(allowed),"本批文件重复、已完成或超出分工")
    for path,f in zip(paths,items):
        before=saved.get(path,{})
        old=before.get("content","")
        offset=f.get("offset",0)
        complete=f.get("complete",True)
        require(type(offset) is int and offset==len(old) and type(complete) is bool,
                "续写位置不符，请按 offsets 继续，勿重复已保存内容")
        require(not old or "complete" in f,"续写必须明确文件是否完成")
        chunk=f["content"]
        require(isinstance(chunk,str) and chunk.strip() and "\x00" not in chunk,"片段需为非空文本")
        if old:
            require(chunk!=old[-before["last"]:] and not chunk.startswith(old) and
                    not (len(old)>=96 and chunk.startswith(old[-96:])), "片段与已保存内容重复，请只补后续代码")
        saved[path]=dict(path=path,content=old+chunk,complete=complete,last=len(chunk))
    # Revalidate paths, all accumulated content and metadata, retaining whitespace exactly.
    result=validate_work(dict(data,files=list(saved.values())),dict(n,paths=list(saved)))
    suggestion=result.get("suggestion",state.get("suggestion"))
    if suggestion:result["suggestion"]=suggestion
    if len(saved)==len(n["paths"]) and all(f["complete"] for f in saved.values()):
        result["files"]=[dict(path=k,content=saved[k]["content"]) for k in n["paths"]]
        return result,None
    return None,dict(files=saved,number=state.get("number",0)+1,summary=result["summary"],suggestion=suggestion)

def instructions(n,context):
    state=n.get("partial",{})
    saved=state.get("files",{})
    missing=pending(n)
    # The original task and ownership remain unchanged. Resume the unfinished file first.
    focus=sorted(missing,key=lambda k:k not in saved)
    if saved or n.get("retry_hint") or n.get("small_batches"):focus=focus[:1]
    context["assignment"]["paths"]=focus
    context["batch"]=dict(remaining=missing,offsets={k:len(saved.get(k,{}).get("content","")) for k in focus},
        completed=[k for k in n["paths"] if k not in missing],previous_summary=state.get("summary",""),
        saved_tails={k:f["content"][-(6000 if k in focus else 800):] for k,f in saved.items()})
    target=4000 if n.get("retry_hint") else 10000
    return f"""
文件可自动分批续写。本次只交 assignment.paths 中的一个或多个待补文件，每个路径最多一次。本次尽量在 {target} 字符内完成一个完整文件或一个连贯片段。小任务可一次交齐。
每项必须原样复制 batch.offsets 对应的整数到 offset。content 仅为新增的原文，必须保留缩进与换行，工作台直接拼接，不添加分隔符。参照 batch.saved_tails 末尾衔接，严禁重复已保存的部分。文件未结束时在完整行处停下并填 complete=false，写到文件真正结束才填 true。不可用占位或省略号。其余待补文件交给下一批，禁止重写 batch.completed。
summary、verification、risks 要概括截至本批的整个任务，说明已实现的接口、自检证据和剩余风险。禁止为了篇幅删减功能、测试或必要配置。"""

class ReviewTooLarge(ValueError):
    pass

def compact(handoffs,budget=72000):
    # For worker context or cross-file synthesis only. Every review slice sees full files.
    count=sum(len(r["files"]) for r in handoffs.values())
    limit=max(120,budget//max(1,count))
    def outline(f):
        body=f["content"]
        if len(body)<=limit:return f
        return dict(path=f["path"],excerpt=True,length=len(body),
                    start=body[:limit*2//3],end=body[-(limit//3):])
    return {k:dict(summary=r["summary"][:1000],files=[outline(f) for f in r["files"]]) for k,r in handoffs.items()}

def review(execute,ctx,unit,notify,token):
    """Use one review normally. If the context is too large, cover every file then integrate findings."""
    try:return execute(ctx,unit,notify,token)
    except ReviewTooLarge:pass
    groups=[]
    size=0
    for n in ctx["nodes"]:
        if not n["paths"]:continue
        for f in n["result"]["files"]:
            cost=len(json.dumps(f,ensure_ascii=False))
            if not groups or size+cost>190000:
                groups.append([])
                size=0
            groups[-1].append(f["path"])
            size+=cost
    issues=[];extra=[];reports=[];needs=[];pending_notes=[]
    for i,paths in enumerate(groups,1):
        require(not token.is_set(),"已停止")
        notify(f"独立分批审查 · {i}/{len(groups)}")
        out=execute(ctx,dict(unit,review_files=paths),notify,token)
        part=validate_review(out,ctx["nodes"])
        reports.append(dict(files=paths,summary=part["summary"][:1600]))
        issues.extend(part["issues"])
        extra.extend(out.get("additions",[]))
        if part["pending"]:pending_notes.append(part["pending"])
        if need:=text(out.get("needs",""),500,True):needs.append(need)
    require(not token.is_set(),"已停止")
    notify("复核跨文件接口和分批审查意见")
    scope=dict(reports=reports,issues=[dict(task=x["task"],reason=x["reason"][:300]) for x in issues[:60]])
    out=execute(ctx,dict(unit,review_overview=scope),notify,token)
    validate_review(out,ctx["nodes"])
    for issue in out["issues"]:
        if issue not in issues:issues.append(issue)
    for item in out.get("additions",[]):
        if item not in extra:extra.append(item)
    if need:=text(out.get("needs",""),500,True):needs.append(need)
    return dict(out,passed=not issues,issues=issues,additions=extra,needs="；".join(dict.fromkeys(needs))[:500],
                pending="；".join([out["pending"],*pending_notes]).strip("；")[:4000])
