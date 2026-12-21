"""Offline EasyEDA Pro folder project. No editor automation or existing document writes."""
from pathlib import Path
import json, uuid, time, subprocess
from team import require

def ident():
    return uuid.uuid4().hex[:16]

def write_signals(folder,names):
    """One independent wire, line and visible NET attribute per signal."""
    name="RelaySignals"
    path=folder/name
    page=path/"sch"/"Interfaces"/"Signals.esch2"
    index=path/(name+".eprj3")
    path.mkdir()
    page.parent.mkdir(parents=True)
    now=int(time.time()*1000)
    timestamp=time.strftime("%Y-%m-%d %H:%M:%S")
    b,s,p=ident(),ident(),ident()
    time_fields=dict(source="",version=str(now),updateTime=now)
    profile=dict(boards={b:dict(uuid=b,title="Board1",zIndex=1)},
                 schematics={s:dict(uuid=s,name="Interfaces",board=b,**time_fields)},
                 sheets={p:dict(uuid=p,title="Signals",schematic_uuid=s,zIndex=1,**time_fields)},
                 pcbs={},panels={},blockSymbols={},simSchematics={},simulations={},owner=dict(uuid=""))
    records=[]
    def line(kind,record_id,**fields):
        head=dict(type=kind,ticket=len(records)+1)
        if record_id:head["id"]=record_id
        def compact(o):return json.dumps(o,ensure_ascii=False,separators=(",",":"))
        records.append(compact(head)+"||"+compact(fields)+"|\n")
    line("DOCHEAD",None,docType="SCH_PAGE",client=ident(),uuid=p,updateTime=now,version=str(now),user={})
    line("META","META",title="Signals",schematic=s,source="",zIndex=1)
    line("CANVAS","CANVAS",originX=0,originY=0)
    for i,signal in enumerate(names):
        y=(len(names)-i)*35
        wire=ident()
        line("WIRE",wire,zIndex=2*i+1)
        line("LINE",ident(),startX=50,startY=y,endX=360,endY=y,yAxisDirection="up",lineGroup=wire,
             strokeColor=None,strokeStyle=None,strokeWidth=None,fillColor=None,fillStyle=None)
        line("ATTR",ident(),parentId=wire,key="NET",value=signal,keyVisible=False,valueVisible=True,
             x=50,y=y,yAxisDirection="up",rotation=0,color=None,fillColor=None,fontFamily=None,
             fontSize=10,underline=None,italic=None,fontWeight=None,align="LEFT_BOTTOM",zIndex=2*i+2)
    meta=dict(name=name,owner_uuid="",creator_uuid="",modifier_uuid="",created_at=timestamp,updated_at=timestamp,
              content="",archive=False,cbb_project=0,thumb="",ticket=len(records),g_ticket=len(records),
              boards=[],block_symbol_attrs_groups={},default_sheet="",branch_uuid="",pcb_count=0,format="folder",
              profile=profile,config=dict(defaultSheet="",settings={}))
    page.write_bytes("".join(records).encode("utf8"))
    index.write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding="utf8")
    check_index(index,page,names)
    return index,page

def check_index(index,page,names):
    profile=json.loads(index.read_text("utf8"))["profile"]
    stream=read_records(page.read_text("utf8"))
    doc=stream[0][1]["uuid"]
    parent=profile["sheets"][doc]["schematic_uuid"]
    require(profile["schematics"][parent]["board"] in profile["boards"] and parent==stream[1][1]["schematic"],"图页与工程目录关联失败")
    wires={h["id"] for h,v in stream if h["type"]=="WIRE"}
    lines={v["lineGroup"] for h,v in stream if h["type"]=="LINE"}
    attrs={v["parentId"]:v["value"] for h,v in stream if h["type"]=="ATTR" and v["key"]=="NET"}
    require(len(wires)==len(names) and wires==lines==set(attrs) and list(attrs.values())==names,"导线与网络名回读不一致")

def read_records(content):
    return [tuple(json.loads(part) for part in row[:-1].split("||",1))
            for row in content.splitlines() if row.endswith("|") and "||" in row]

def validate(exe,page):
    require(exe and Path(exe).is_file(),"未绑定嘉立创 EDA 专业版")
    call=subprocess.run([exe,"format","validate","--file",str(page)],creationflags=subprocess.CREATE_NO_WINDOW,
                        stdin=subprocess.DEVNULL,capture_output=True,timeout=45)
    try:result=json.loads(call.stdout.decode("utf-8-sig").strip())
    except (UnicodeError,ValueError):raise ValueError("未收到校验报告，请确认客户端支持 format validate") from None
    return result,call.returncode

# Static inspection code for a new, isolated editor only. Never evaluate the
# contents of project files or model output as executable source.
_READBACK="""const target=__CLI__.args.path;
if((await eda.dmt_Project.getReadyState())==='notLoaded'){
  const opened=await eda.dmt_Project.openProject(target);
  if(!opened && (await eda.dmt_Project.getReadyState())==='notLoaded')throw Error('工程未加载');
}
await eda.dmt_Project.waitForReady(undefined,12000);
const pages=await eda.dmt_Schematic.getAllSchematicPagesInfo();
if(!pages || pages.length!==1 || pages[0].name!=='Signals' || pages[0].uuid!==__CLI__.args.sheet)
  throw Error('当前图页与新生成的工程不符');
const tab=await eda.dmt_EditorControl.openDocument(pages[0].uuid);
if(!tab || !await eda.dmt_EditorControl.waitForDocumentReady(tab,16000))throw Error('图页未就绪');
const wires=await eda.sch_PrimitiveWire.getAll();
return wires.map(w=>({net:w.getState_Net(),line:w.getState_Line()}));"""

def readback(exe,index,names):
    import shutil, tempfile
    def call(*args):
        result=subprocess.run([exe,*args],capture_output=True,stdin=subprocess.DEVNULL,
                              timeout=90,creationflags=subprocess.CREATE_NO_WINDOW)
        obj=json.loads(result.stdout.decode("utf-8-sig").strip())
        require(result.returncode==0 and obj.get("ok") is True,(obj.get("error") or {}).get("message","客户端操作失败"))
        return obj["value"]
    # A dedicated duplicate avoids side effects from the editor's sync.
    with tempfile.TemporaryDirectory(prefix="RelaySignals-") as tmp:
        target=shutil.copytree(index.parent,Path(tmp)/index.stem)/index.name
        sheet=next(iter(json.loads(target.read_text("utf8"))["profile"]["sheets"]))
        session=call("open","--path",str(target),"--headless")
        sid=session["sessionId"]
        require(sid and session.get("headless") is True and Path(session["path"]).resolve()==target.resolve(),"独立会话与目标不匹配，停止回读")
        try:
            time.sleep(3)
            call("invoke","--session",str(sid),"--code","return await eda.dmt_Project.getReadyState();")
            args=json.dumps(dict(path=str(target),sheet=sheet),ensure_ascii=False)
            for attempt in range(3):
                try:
                    observed=call("invoke","--session",str(sid),"--code",_READBACK,"--args",args)
                    break
                except ValueError as err:
                    if str(err)!="工程未加载" or attempt==2:raise
                    time.sleep(2)
            expected=sorted((name,[50,y,360,y]) for name,y in zip(names,range(35*len(names),0,-35)))
            require(isinstance(observed,list) and sorted((o["net"],o["line"]) for o in observed)==expected,"回读网络名或坐标不一致")
        finally:
            closed=call("session","close","--session",str(sid),"--destroy")
            require(closed.get("status")=="closed","独立编辑会话未正常关闭")
    return observed
