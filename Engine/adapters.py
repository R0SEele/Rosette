"""Typed adapters. Only trusted programs, fixed argument forms and new isolated jobs."""
import csv, hashlib, json, math, os, re, shutil, struct, subprocess, time, zipfile
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree as ET
import integrations as it
import runner, tool_profiles as profiles, verification
from team import require

class InputError(ValueError):
    """The owner can correct the input without changing the test or tool installation."""

def check(test,why):
    if not test:raise InputError(why)

def save(dest,body):
    dest.write_text(body,encoding="utf-8",newline="\n")

def execute(exe,args,folder,token,timeout=90,stdin=None):
    """Run directly. No shell, no inherited project folder, no user-provided scripts."""
    require(exe.is_absolute() and exe.is_file() and exe.suffix.lower()==".exe","请重新检测工程组件")
    require(not token.is_set(),"已停止")
    log=folder/"process.log"
    env={k:v for k,v in os.environ.items() if k.upper() not in
         ("PYTHONPATH","PYTHONHOME","MATLABPATH","C_INCLUDE_PATH","CPATH","GCC_EXEC_PREFIX","COMPILER_PATH","CCC_OVERRIDE_OPTIONS")}
    with log.open("wb") as out, (folder/"stdin.txt").open("w+b") as feed:
        if stdin:
            feed.write(stdin.encode("ascii"))
            feed.seek(0)
        proc=subprocess.Popen([str(exe),*args],cwd=folder,env=env,stdin=feed,stdout=out,
                              stderr=subprocess.STDOUT,creationflags=runner.HIDDEN)
        try:
            start=time.monotonic()
            while proc.poll() is None:
                require(not token.wait(.15),"已停止")
                require(time.monotonic()-start<timeout and log.stat().st_size<=8000000,"工具运行超时或日志过长")
        finally:runner.stop_process(proc)
    raw=log.read_bytes()[:8000000]
    try:body=raw.decode("utf-8")
    except UnicodeError:body=raw.decode("gb18030","replace")
    body=body.replace("\r","").replace(str(folder),"工程").replace(folder.as_posix(),"工程")
    if re.search(r"(?i)(?:licen[sc]e (?:error|checkout|failed)|no valid licen[sc]e|failed to check out|access is denied)",body):
        raise ValueError("请检查工具版本、许可和访问权限。")
    return proc.returncode,body

def fields(body,*keys):
    try:data=json.loads(body)
    except (ValueError,RecursionError):raise InputError("需要有效的 JSON 参数文件") from None
    check(isinstance(data,dict) and set(data)==set(keys),"请只填写 "+", ".join(keys))
    return [data[k] for k in keys]

def netlist(key,exe,folder,body,token):
    parts,nets=fields(body,"parts","nets")
    check(isinstance(parts,list) and 1<=len(parts)<=200 and isinstance(nets,dict) and 1<=len(nets)<=500,"请核对器件和网络数量")
    refs=set()
    lines=[]
    for part in parts:
        check(isinstance(part,list) and len(part)==3 and all(isinstance(v,str) and re.fullmatch(r"[A-Za-z0-9_+.-]{1,32}",v) for v in part),"器件需要位号、封装、值")
        ref,package,value=part
        check(re.fullmatch(r"[A-Za-z]+\d+",ref) and ref.upper() not in refs,"器件位号无效或重复")
        refs.add(ref.upper())
        lines.extend(["[",ref,package,value,"]"])
    pins=set()
    expected={}
    for net,items in nets.items():
        check(re.fullmatch(r"[A-Za-z0-9_+-]{1,32}",net) and net.upper() not in expected and isinstance(items,list) and 2<=len(items)<=500,"网络名重复或连接少于两个引脚")
        lines.extend(["(",net])
        expected[net.upper()]=set()
        for pin in items:
            check(isinstance(pin,str) and re.fullmatch(r"[A-Za-z]+\d+\.[a-zA-Z0-9]{1,8}",pin) and pin.split(".")[0].upper() in refs and pin.upper() not in pins,"引脚不存在、重复或连接了多个网络")
            pins.add(pin.upper())
            expected[net.upper()].add(pin.upper())
            lines.append(pin.replace(".","," if key=="proteus" else "-"))
        lines.append(")")
    check({p.split(".")[0] for p in pins}==refs,"有器件未接入任何网络")
    save(folder/"board.net","\n".join(lines)+"\n")
    outputs=["board.net"]
    if key=="proteus":
        code,_=execute(exe,["board.net","TANGO"],folder,token)
        sdf=folder/"board.sdf"
        require(code==0 and sdf.is_file(),"SDFGEN 没有生成网表")
        doc=sdf.read_text("ascii").upper().splitlines()
        require("*PARTLIST,"+str(len(parts)) in doc and "*NETLIST,"+str(len(nets)) in doc,"SDF 器件数或网络数发生变化")
        i=doc.index("*NETLIST,"+str(len(nets)))+1
        for name,items in expected.items():
            while i<len(doc) and not doc[i]:i+=1
            require(doc[i:i+1]==[name+","+str(len(items))] and
                    {s.replace(",PS,", ".") for s in doc[i+1:i+1+len(items)]}==items,"SDF 网络或引脚与输入不匹配")
            i+=len(items)+1
        outputs+=["board.sdf"]
    return f"{len(parts)} 个器件 · {len(nets)} 个网络 · {len(pins)} 个引脚",outputs

def mesh(key,exe,folder,body,token):
    vertices,faces,edges=[],[],Counter()
    for line in body.splitlines():
        words=line.split()
        if not words or words[0].startswith("#"):continue
        check(len(words)==4 and words[0] in ("v","f"),"OBJ 仅支持三维顶点和正整数索引三角面")
        if words[0]=="v":
            check(all(re.fullmatch(r"[-+0-9.eE]{1,24}",s) for s in words[1:]),"顶点坐标格式错误")
            try:point=tuple(map(float,words[1:]))
            except ValueError:raise InputError("顶点不是数值") from None
            check(all(abs(n)<=100000 for n in point),"超出模型尺寸范围")
            vertices.append(point)
        else:
            check(all(re.fullmatch("[1-9][0-9]{0,5}",s) and int(s)<=len(vertices) for s in words[1:]),"三角面引用了不存在的顶点")
            a,b,c=map(int,words[1:])
            check(len({a,b,c})==3,"三角面顶点重复")
            faces.append((a,b,c))
            edges.update(((a,b),(b,c),(c,a)))
    check(len(faces)>=4 and all(n==1 and edges[b,a]==1 for (a,b),n in edges.items()),"网格未封闭、重面或法线方向不一致")
    volume=0
    with (folder/"model.stl").open("wb") as out:
        out.write(bytes(80)+struct.pack("<I",len(faces)))
        for face in faces:
            a,b,c=(vertices[i-1] for i in face)
            u,v=([w-x for w,x in zip(p,a)] for p in (b,c))
            normal=[u[i-2]*v[i-1]-u[i-1]*v[i-2] for i in range(3)]
            length=math.hypot(*normal)
            check(length>1e-10,"存在零面积面")
            volume+=sum(x*y for x,y in zip(a,normal))/6
            out.write(struct.pack("<12fH",*(x/length for x in normal),*a,*b,*c,0))
    check(volume>1e-9,"体积为零或法线朝内")
    raw=(folder/"model.stl").read_bytes()
    require(len(raw)==84+50*len(faces) and struct.unpack_from("<I",raw,80)[0]==len(faces),"STL 回读失败")
    outputs=["model.stl"]
    if key=="bambu":
        code,_=execute(exe,["--export-3mf","model.3mf","model.stl"],folder,token)
        require(code==0 and (folder/"model.3mf").is_file() and json.loads((folder/"result.json").read_text("utf8"))["return_code"]==0,"未确认 Bambu Studio 导出成功")
        with zipfile.ZipFile(folder/"model.3mf") as archive:
            require("3D/3dmodel.model" in archive.namelist() and sum(i.file_size for i in archive.infolist())<32000000 and not archive.testzip(),"3MF 模型包不完整")
            count=sum(archive.read(f).count(b"<triangle ") for f in archive.namelist() if f.endswith(".model"))
            check(count==len(faces),"3MF 回读面数与输入不一致")
        outputs+=["model.3mf","result.json"]
    return f"{len(faces)} 个三角面 · {volume:.4g} mm³",outputs

def plate(key,exe,folder,body,token):
    values=fields(body,"width","height","hole","margin","thickness")
    check(all(type(n) in (int,float) and 0<n<5000 for n in values),"各尺寸必须是 0 至 5000 mm 之间的数值")
    w,h,d,m,t=values
    check(d/2<m and 2*m+d<min(w,h),"孔位、孔径与板框冲突")
    if key in ("acad","ult"):
        file=Path(it.make_dxf(folder,w,h,d,m).splitlines()[-1])
        doc=file.read_text("ascii")
        require(doc.count("CIRCLE")==4 and doc.count("LINE\n8")==4,"板框回读失败")
        shutil.copyfile(file,folder/"outline.dxf")
        return f"{w} × {h} mm · 4 孔 Ø{d} mm",["outline.dxf"]
    if key=="sw":
        template=profiles.template()
        require(template,"缺少 SOLIDWORKS 模板")
        part=folder/"plate.SLDPRT"
        # COM can keep the previous isolated process alive briefly after ExitApp.
        for attempt in range(5):
            code,log=execute(it.ROOT/"SolidPlate.exe",[str(part),*map(str,values),str(template)],folder,token,240)
            if not code or "已有 SOLIDWORKS 进程" not in log or attempt==4:break
            require(not token.wait(2),"已停止")
        require(code==0 and part.is_file() and part.stat().st_size>1024,log[-350:] or "原生零件生成失败")
        return log.splitlines()[0],["plate.SLDPRT"]
    save(folder/"generate.py",f"""import FreeCAD as App, Part, math
w,h,d,m,t={tuple(values)!r}
doc=App.newDocument('Plate')
s=Part.makeBox(w,h,t)
for x in (m,w-m):
    for y in (m,h-m):
        s=s.cut(Part.makeCylinder(d/2,t,App.Vector(x,y,0)))
assert s.isValid() and len(s.Solids)==1 and abs(s.Volume-(w*h-math.pi*d*d)*t)<0.0001*s.Volume
obj=doc.addObject('Part::Feature','Plate')
obj.Shape=s
doc.recompute()
doc.saveAs('plate.FCStd')
s.exportStep('plate.step')
print('ROSETTE_PLATE_OK')
""")
    code,log=execute(exe,["generate.py"],folder,token)
    require(code==0 and "ROSETTE_PLATE_OK" in log and zipfile.is_zipfile(folder/"plate.FCStd") and
            (folder/"plate.step").read_bytes().startswith(b"ISO-10303-21"),"FreeCAD 未生成完整的零件与 STEP")
    return f"{w} × {h} × {t} mm · 单实体",["plate.FCStd","plate.step"]


def isolated_source(source):
    import probes
    check(isinstance(source,str) and 0<len(source)<=80000 and source.isascii()
          and not re.search(r"[#\x00\\]|__attribute__|__declspec|__builtin_|incbin",source,re.I)
          and probes.safe_c(source),"仅支持独立 ASCII 源码，不允许外部包含、汇编、编译指令或脚本")

def hex_size(raw):
    total=0
    records=raw.splitlines()
    check(records and records[-1].upper()==b":00000001FF","固件缺少结束记录")
    for i,line in enumerate(records):
        check(re.fullmatch(rb":[A-Fa-f0-9]{10,520}",line) and len(line)%2==1,"固件 HEX 格式错误")
        b=bytes.fromhex(line[1:].decode("ascii"))
        check(len(b)==b[0]+5 and sum(b)%256==0 and b[3]<=5 and (b[3]!=1 or i==len(records)-1),"HEX 长度、记录或校验和无效")
        if b[3]==0:total+=b[0]
    check(total>0,"HEX 没有程序数据")
    return total

def board(key,endpoint,folder,body,files,token):
    import firmware
    data=firmware.parse_spec(body,files,key=="mx")
    part=data["part"]
    if key=="keil":uv,mx=endpoint
    else:mx=endpoint
    try:project=it.cube(mx,folder,part,"Board",token=token,return_project=True,configuration=data)
    except ValueError as exc:
        if "RefName" in str(exc):raise InputError(str(exc)) from None
        raise
    src=project.parent.parent
    main=firmware.inspect_generated(data,project)
    outputs=["Board.zip"]
    summary=part+" · 已核对 IOC、HAL 与 MDK 基线"
    if key=="keil":
        firmware.integrate(data,project,main)
        info=firmware.build(uv,project,folder,part,token)
        info.update(board=data["_board"],sources=data.get("_mapping",{}))
        outputs+=["Board.hex","build.log","Board.bin","Board.axf","Board.map","memory.json","rebuild.log"]
    with zipfile.ZipFile(folder/"Board.zip","w",zipfile.ZIP_DEFLATED) as z:
        for f in sorted(src.rglob("*")):
            if f.is_file() and f.suffix.lower() in {".c",".h",".s",".inc",".ioc",".uvprojx",".uvoptx",".sct",".txt",".pdsc",".a",".lib",".hex"}:
                require(it.inside(src,f)==f,"生成目录含外部引用")
                z.write(f,"Board/"+f.relative_to(src).as_posix())
    with zipfile.ZipFile(folder/"Board.zip") as z:
        require("Board/MDK-ARM/Board.uvprojx" in z.namelist() and "Board/Board.ioc" in z.namelist() and not z.testzip(),"工程归档失败")
    if key=="keil":
        info["reproducible"]=firmware.rebuild(uv,folder/"Board.zip",folder,part,info,token)
        save(folder/"memory.json",json.dumps(info,ensure_ascii=False,indent=2))
        summary=f"{part} · 两次固件一致 · Flash {info['flash_bytes']}/{info['flash_capacity']} B · RAM {info['ram_bytes']}/{info['ram_capacity']} B · HEX、BIN 及入口已核对，未烧录"
    return summary,outputs


def compile_source(key,exe,folder,body,token):
    if key=="ard":
        fqbn,source=fields(body,"fqbn","source")
        isolated_source(source)
        check(fqbn in ("arduino:avr:uno","arduino:avr:mega","arduino:avr:leonardo","arduino:avr:nano"),"支持 Arduino AVR 的 uno、mega、leonardo 或 nano")
        (folder/"Sketch").mkdir()
        save(folder/"Sketch/Sketch.ino",source)
        code,log=execute(exe,["compile","--fqbn",fqbn,"--output-dir","output","Sketch"],folder,token,240)
        require(not re.search("not installed|platform not found|core not found",log,re.I),"请先安装对应的 Arduino AVR 核心")
        check(not code,log[-500:] or "Arduino 编译失败")
        source=folder/"output/Sketch.ino.hex"
        size=hex_size(source.read_bytes())
        shutil.copyfile(source,folder/"Sketch.hex")
        return f"{fqbn} · HEX 校验通过，{size} 字节，未上传",["Sketch.hex"]
    import probes
    cpu,source=fields(body,"cpu","source")
    check(cpu in probes.CPUS,"请填写支持的 Cortex-M 内核")
    isolated_source(source)
    save(folder/"unit.c",source)
    flags=["--target=arm-none-eabi"] if exe.name.lower()=="clang.exe" else []
    code,log=execute(exe,[*flags,"-mthumb","-mcpu="+cpu,"-std=c11","-c","unit.c","-o","unit.o"],folder,token)
    check(code==0,log[:500] or "C 编译错误")
    data=(folder/"unit.o").read_bytes()
    require(data.startswith(b"\x7fELF\x01\x01") and len(data)>52 and data[16:20]==b"\x01\x00\x28\x00","未生成 Arm ELF 目标文件")
    return f"{cpu} · {len(data)} 字节 Arm 目标文件，未链接",["unit.o"]

def rtl(key,exe,folder,body,token):
    if key=="td":
        family,device,top,source=fields(body,"family","device","top","source")
        check(isinstance(family,str) and re.fullmatch("[a-zA-Z][a-zA-Z0-9_]{0,19}",family),"请核对 TD 器件系列")
    else:device,top,source=fields(body,"device","top","source")
    check(isinstance(device,str) and re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_-]{2,48}",device),"器件名称格式无效")
    check(isinstance(top,str) and re.fullmatch("[a-zA-Z][a-zA-Z0-9_]{0,50}",top),"顶层名无效")
    check(isinstance(source,str) and len(source)<=100000 and source.isascii() and verification.check_hdl(source)
          and not re.search(r"(?i)\$|\x60|\\|\(\*|pragma|synthesis\s+translate|altera_attribute|readmem|init_file",source)
          and re.search(r"\bmodule\s+"+top+r"\b",source),"仅支持无外部依赖或综合指令的纯 Verilog，请核对顶层名")
    save(folder/"top.v",source)
    if key=="td":
        stdin=f"""if {{[catch {{
create_project -family {family} -device {device} board .
add_files top.v
read_verilog -file top.v -top {top}
check_rtl
close_project
}} msg]}} {{puts "ROSETTE_FAILED $msg"; exit 1}}
puts ROSETTE_DONE
exit
"""
        code,log=execute(exe,[],folder,token,150,stdin)
        check(not code and "ROSETTE_DONE" in log and f"Current top model is {top}\n" in log and "ROSETTE_FAILED" not in log and
              not re.search(r"\b(?:error|fatal)\b",log,re.I),"TD 未确认 RTL · "+log[-450:])
        project=folder/"board.al"
        text=project.read_text("utf8")
        check("<Device>"+device+"</Device>" in text and 'Path="top.v"' in text,"生成工程的器件或源码不一致")
        save(project,re.sub(r'(<Project\b[^>]*\bPath=")[^"]*"',r'\g<1>."',text,count=1))
        outputs=["board.al","top.v"]
    else:
        save(folder/"board.qpf",'PROJECT_REVISION = "board"\n')
        save(folder/"board.qsf",f"set_global_assignment -name DEVICE {device}\nset_global_assignment -name TOP_LEVEL_ENTITY {top}\nset_global_assignment -name VERILOG_FILE top.v\n")
        code,log=execute(exe,["board","--analysis_and_elaboration"],folder,token,240)
        check(not code and re.search("successful|0 errors",log,re.I) and not re.search("Error \\(",log),"Quartus 未确认分析通过 · "+log[-450:])
        outputs=["board.qpf","board.qsf","top.v"]
    save(folder/"rtl.txt",log)
    return f"{device} · 顶层 {top} · 未生成位流",outputs+["rtl.txt"]


def native_check(key,exe,folder,path,body,token):
    if key=="lc":
        import eda_pro
        names=[n.strip() for n in body.splitlines() if n.strip()]
        check(1<=len(names)<=35 and len(set(names))==len(names) and all(re.fullmatch(r"[\w+./ -]{1,40}",n) for n in names),"请提供 1 至 35 个不同信号名，每行一个")
        index,page=eda_pro.write_signals(folder,names)
        code,log=execute(exe,["format","validate","--file",str(page)],folder,token,60)
        report=json.loads(log.strip().lstrip("\ufeff"))
        value=report.get("value") or {}
        require(not code and report.get("ok") is True and value.get("ok") is True and value.get("summary",{}).get("error")==0,"客户端未确认图页格式通过")
        eda_pro.check_index(index,page,names)
        save(folder/"validation.json",json.dumps(report,ensure_ascii=False))
        return f"信号草图 · {len(names)} 组 · 格式错误 0 项",[f.relative_to(folder).as_posix() for f in (index,page)]+["validation.json"]
    if key=="mat":
        save(folder/"unit.m",body)
        script="r=checkcode('unit.m','-id','-struct');writelines(string(jsonencode(r)),'analysis.json','Encoding','UTF-8');disp('ROSETTE_DONE');"
        code,log=execute(exe,["-wait","-nosplash","-batch",script],folder,token,180)
        require(not code and "ROSETTE_DONE" in log,"未收到 MATLAB 分析结果，请检查许可和版本")
        data=json.loads((folder/"analysis.json").read_text("utf-8-sig"))
        rows=[data] if isinstance(data,dict) else data
        require(isinstance(rows,list),"MATLAB 报告格式异常")
        for item in rows:
            check(item["id"] not in ("SYNER","PARSE","ENDCT","ENDCT2","NOEND","ERR"),f"第 {item['line']} 行 · "+item["message"][:300])
        return f"Code Analyzer 返回 {len(rows)} 条提示，未运行脚本",["analysis.json"]
    if key=="kicad":
        suffix=Path(path).suffix.lower()
        check(not re.search(r'(?i)\(sheet\s|\(image\s|\(model\s|\(file\s|https?://|\\\\|\$\{',body),"只接受内嵌元件的单页工程或无外部引用的 PCB")
        check(body.strip().startswith("("+suffix[1:]) and "(version " in body,"请核对 KiCad 文件头")
        save(folder/("board"+suffix),body)
        args=["sch","erc"] if suffix==".kicad_sch" else ["pcb","drc"]
        code,log=execute(exe,[*args,"--severity-error","--exit-code-violations","-o","report.rpt","board"+suffix],folder,token)
        report=folder/"report.rpt"
        require(code in (0,5) and report.is_file() and report.stat().st_size>10,"未取得 KiCad 检查报告 · "+log[-200:])
        check(not code,"KiCad 错误 · "+report.read_text("utf8",errors="replace")[:480])
        return args[1].upper()+" · 默认规则下无错误级违规",["report.rpt"]
    import multisim
    try:source,_=multisim.parse(body,dict(node="0",command="op"))
    except ValueError as exc:raise InputError(str(exc)) from None
    check(not re.search(r"(?i)SIN\(|PULSE\(",source),"工作点只支持直流电源")
    save(folder/"circuit.cir",source.replace("\n.end","\n.op\n.end"))
    code,log=execute(exe,["-b","circuit.cir"],folder,token)
    require(not code and (folder/"circuit.raw").is_file(),"LTspice 未生成仿真数据，请确认支持批处理")
    raw=(folder/"circuit.raw").read_bytes()
    header=raw[:8192].replace(b"\0",b"").lower()
    check(b"operating point" in header and re.search(rb"no\. points:\s*[1-9]",header) and b"binary:" in header and len(raw)>100,"未找到有效的工作点数据")
    return "已生成直流工作点 RAW，未检验电压范围",["circuit.raw","circuit.log","circuit.cir"]

def documents(key,folder,path,body,files):
    if key=="py":
        try:
            if path.lower().endswith(".py"):units=[body]
            else:
                cells=json.loads(body)["cells"]
                units=["".join(c["source"]) for c in cells if c["cell_type"]=="code"]
            check(units and all(s.strip() for s in units),"缺少 Python 代码")
            for i,unit in enumerate(units):compile(unit,f"unit_{i+1}","exec",dont_inherit=True)
        except (SyntaxError,RecursionError,OverflowError,KeyError,TypeError,ValueError) as exc:
            raise InputError("Python 代码或笔记本格式错误 · "+str(exc)) from None
        return f"{len(units)} 个代码单元 · 仅语法检查",[]
    if key=="vscode":
        names=[p.strip() for p in body.splitlines() if p.strip()]
        check(names and all(k in files and k!=path for k in names),"请逐行列出可读取的完整交付路径，包含岗位目录")
        dirs=sorted({Path(p).parent.as_posix() for p in names})
        from team import safe_path
        check(len(names)<=110,"工作区最多收录 110 份交付源码")
        with zipfile.ZipFile(folder/"Workspace.zip","w",zipfile.ZIP_DEFLATED) as z:
            z.writestr("Product.code-workspace",json.dumps(dict(folders=[dict(path=d) for d in dirs]),ensure_ascii=False,indent=2))
            for item in dict.fromkeys(names):
                check(item.lower()!="product.code-workspace","源码路径与工作区文件冲突")
                z.writestr(safe_path(item),files[item].encode("utf8"))
        return f"关联 {len(dirs)} 个交付目录 · 解压后打开",["Workspace.zip"]
    if key=="iar":
        try:
            verification.engineering(path,".ewp",body,files)
            doc=ET.fromstring(body)
            names=[i.text for i in doc.findall("configuration/name")]
            refs=doc.findall(".//file/name")
            check(all(names) and refs and all(s.text and not re.search(r"[\[$]|^[\\/]|:",s.text.replace("\\","/").removeprefix("$PROJ_DIR$/")) for s in refs),"需使用可移植的工程源码引用")
        except (ValueError,ET.ParseError) as exc:raise InputError(str(exc)) from None
        return f"{len(names)} 个配置 · {len(refs)} 个文件引用 · 未构建",[]
    rows=list(csv.reader(body.splitlines()))
    check(1<len(rows)<=1001 and rows[0]==["address","name"],"点表首行应为 address,name")
    points={}
    for row in rows[1:]:
        check(len(row)==2 and re.fullmatch("[IQ][0-9]{1,4}[.][0-7]",row[0]) and re.fullmatch(r"[\w][\w -]{0,48}",row[1]),"请核对点位和名称，例如 I0.0,Start")
        k=(row[0][0],int(row[0][1:-2]),row[0][-1])
        check(k not in points and row[1] not in points.values(),"点位地址或名称重复")
        points[k]=row[1]
    with (folder/"points.csv").open("w",encoding="utf-8-sig",newline="") as file:
        out=csv.writer(file)
        out.writerow(rows[0])
        for k in sorted(points):out.writerow([f"{k[0]}{k[1]}.{k[2]}",points[k]])
    return f"{len(points)} 个点位 · 地址与名称无重复",["points.csv"]

def perform(key,endpoint,folder,path,body,files,token):
    if key in ("keil","mx"):return board(key,endpoint,folder,body,files,token)
    exe=Path(endpoint)
    if key in ("ad","proteus"):return netlist(key,exe,folder,body,token)
    if key in ("edraw","bambu"):return mesh(key,exe,folder,body,token)
    if key in ("acad","ult","sw","fc"):return plate(key,exe,folder,body,token)
    if key in ("ren","ard","cubeide"):return compile_source(key,exe,folder,body,token)
    if key in ("td","quartus"):return rtl(key,exe,folder,body,token)
    if key in ("mat","spice","lc","kicad"):return native_check(key,exe,folder,path,body,token)
    require(key in ("py","vscode","esim","iar"),"没有对应的文件处理器")
    return documents(key,folder,path,body,files)
