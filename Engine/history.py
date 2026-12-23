"""Revision history for legacy folders and transactional desktop databases."""
from pathlib import Path
import copy, json, re
import assurance, contracts, delivery, project_ops, quality, repair, shared
from team import require, text

def versions(e,p):
    if e.store:
        return [int(row[0]) for row in e.store.db.execute(
            "SELECT revision FROM snapshots WHERE project=? AND kind='revise' ORDER BY revision DESC",(p["id"],))]
    directory=e.root/p["id"]
    return sorted([int(m[1]) for f in directory.glob("revision-*.json") if (m:=re.fullmatch(r"revision-(\d+)\.json",f.name))],reverse=True)

def previous(e,p,rev):
    require(type(rev) is int and rev in versions(e,p),"没有此版本")
    if e.store:data=e.store.read_snapshot(p["id"],"revise",rev)
    else:data=json.loads((e.root/p["id"]/f"revision-{rev}.json").read_text("utf8"))
    require(data["id"]==p["id"] and data["rev"]==rev,"工程版本信息不一致")
    return data

def update(e,p,action,d):
    from engine import log
    require(p["rev"]==d["rev"] and p["id"] not in e.maintaining,"项目有新变化，请重新打开")
    if action=="history":
        rows=[]
        for rev in versions(e,p)[:60]:
            old=previous(e,p,rev)
            rows.append(dict(rev=rev,time=old["updated"],status=old["status"],label=old.get("milestone") or next(
                (x["msg"] for x in old.get("events",[]) if x["msg"]),"自动保留"),count=len(quality.files_of(old))))
        return dict(items=rows,current=quality.fingerprint(p),diagnostics=project_ops.diagnostics(p))
    if action in ("diff","restore_revision","merge_revision"):
        old=previous(e,p,d["revision"])
        if action=="diff":
            items=project_ops.diff(p,old)
            name=d.get("path")
            delta=project_ops.patch_text(quality.files_of(old).get(name,""),quality.files_of(p).get(name,""),name) if name else ""
            return dict(items=items,diff=delta)
    require(not any(k[0]==p["id"] for k in e.active) and p["status"] in ("approval","ready","changes","paused","failed","done")
            and len(p["nodes"])>1,"请先完成规划、暂停并等待任务结束")
    require(p["status"]!="done" or action=="milestone","已验收的项目已锁定")
    candidate=copy.deepcopy(p)
    if action=="milestone":
        point=dict(p,milestone=text(d["label"],150))
        e.snapshot(point)
        msg="已保存里程碑 · "+point["milestone"]
    else:
        require(d.get("confirmed") is True,"请先检查影响范围并确认")
        if action=="restore_revision":
            candidate=old
            require(p.get("workspace")==candidate.get("workspace"),"工作区已变更，请先切回原工作区或选择合并文件")
            candidate.update(rev=p["rev"],events=copy.deepcopy(p["events"]),permissions={},access_log=p.get("access_log",[]),
                             token_usage=p.get("token_usage",{}),turns=p.get("turns",[]),token_budget=p.get("token_budget",0))
            candidate.pop("milestone",None)
            for n in candidate["nodes"]:
                n.pop("session",None)
                if n["state"]=="active":n["state"]="pending"
            if candidate.get("status") in ("planning","stopping","working"):candidate.update(status="paused")
            if candidate.get("collaboration"):shared.snapshot(candidate)
            if candidate["status"] in ("ready","done"):
                try:quality.artifact_files(candidate)
                except (ValueError,OSError,KeyError):
                    candidate.update(status="ready",hold=dict(kind="tool",message="历史产物不可用，已恢复源文件，请复验。"))
                    candidate.pop("delivery",None)
            msg=f"已恢复第 {d['revision']} 版，原版本已保留"
        elif action=="merge_revision":
            before=quality.files_of(old)
            paths=d["paths"]
            require(isinstance(paths,list) and set(paths)<=before.keys(),"请选择历史版本中的文件")
            edits=[dict(path=k,base=d["bases"][k],content=before[k]) for k in paths]
            dirty=project_ops.apply_patch(candidate,edits)
            msg="已合并所选文件，待复验 · "+"、".join(dirty)
        elif action=="patch":
            dirty=project_ops.apply_patch(candidate,d["edits"])
            msg="已更新工程副本，影响 "+"、".join(dirty)
        elif action=="dependencies":
            dirty=project_ops.revise_edges(candidate,d["edges"])
            msg="已调整依赖 · "+"、".join(dirty)
        elif action=="add_task":
            key=project_ops.add_task(candidate,d)
            msg="已增补 "+key+"，其他已通过任务保留"
        elif action=="criteria":
            rows=contracts.normalize(d["requirements"],candidate["nodes"],strict=True)
            links=contracts.interfaces(d["interfaces"],candidate["nodes"])
            tests=contracts.cases(d["cases"],candidate["nodes"],rows)
            reason=text(d["reason"],600)
            candidate.update(requirements=rows,requirements_strict=True,interfaces=links,cases=tests)
            candidate.pop("contract_gaps",None)
            if d.get("reset_benches") is True:candidate.pop("test_baseline",None)
            project_ops.review_again(candidate)
            msg="已调整验收依据，须重新审查 · "+reason
            candidate.setdefault("criteria_changes",[]).append(dict(rev=p["rev"],reason=reason))
        else:raise ValueError("不支持的版本操作")
        e.snapshot(p)
    log(candidate,"",msg)
    e.save(candidate)
    e.jobs[p["id"]]=candidate
    return dict(message=msg,rev=candidate["rev"])

def request(e,action,d):
    with e.lock:
        require(d["id"] in e.jobs,"请打开要操作的项目")
        return update(e,e.jobs[d["id"]],action,d)
