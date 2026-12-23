namespace Rosette;

public partial class Shell {
    string toolKind="",toolFamily="",query="";
    bool installedOnly;
    string capability="";
    JsonNode LastSample(JsonNode t){
        var last=meta["samples"]?[t.S("id")];
        return last!=null&&last.S("binding")==t.S("path")&&meta["profiles"][t.S("id")].B("ready")?last:null;
    }
    IEnumerable<(string,string)> Families()=>meta.Map("platforms").Select(kv=>(kv.Key,kv.Value.S()));
    FrameworkElement Tools(){
        var tools=meta.Map("tools").Select(kv=>kv.Value).ToList();
        var cat=Select(new[]{("","全部工程类型")}.Concat(meta.Keys("type_order").Where(k=>k!="general").Select(k=>(k,Kind(k)))),toolKind).Wide(177);
        var sub=new ContentControl{HorizontalContentAlignment=HorizontalAlignment.Stretch}.Wide(184).Gap(8,0,8);
        var text=Input(query,1,100);text.ToolTip="搜索软件或扩展名";
        var local=Check("仅已安装",installedOnly).Gap(10);
        var mode=Select(new[]{("","全部能力"),("后台执行","后台执行"),("文件处理","文件处理"),("设备检查","设备检查"),("人工操作","人工操作"),("需配置","需配置")},capability).Wide(133);
        var list=V();
        void Draw(){
            list.Children.Clear();
            var matches=tools.Where(t=>(!installedOnly||t.S("path")!="")&&(toolKind==""||t.Keys("kinds").Contains(toolKind))&&
                (toolFamily==""||t.Keys("matches").Contains(toolFamily))&&
                (capability==""||(capability=="需配置"?meta["profiles"][t.S("id")].S("status") is "需配置" or "未检测":meta["profiles"][t.S("id")].S("mode")==capability))&&
                (t.S("name")+" "+meta["profiles"][t.S("id")].S("title")+" "+Join(meta["profiles"][t.S("id")].Keys("suffixes"))+" "+Join(t.Keys("aliases"))+" "+string.Join(" ",t.Keys("ext"))+" "+Roles(t)).Contains(query.Trim().TrimStart('.'),StringComparison.OrdinalIgnoreCase));
            foreach(var t in matches.OrderByDescending(t=>t.S("path")!="")){
                string k=t.S("id");var exists=t.S("path")!="";
                var profile=meta["profiles"][k];
                var last=LastSample(t);
                var scope=last==null?profile.S("status"):last.S("kind")+(last.B("ok")?"通过":"失败");
                var act=H(Ui.Tag(scope,last==null?profile.B("ready")&&profile.S("mode")!="文件处理":last.B("ok")).Hint(profile.S("detail")),
                    exists&&k is not ("arm" or "node")?Btn(k=="ssh"?"设备":"启动",()=>{if(k=="ssh")Go("devices");else Launch(k);},"arrow-up-right").Gap(10):null,
                    Btn("配置",()=>ToolDetail(t),"settings-2","bare").Gap(4));
                list.Put(ListItem(RoleIcon(t.Keys("roles")[0]),t.S("name"),profile.S("title")+"    ·    "+(exists?Brief(Roles(t),26):"未检测到主程序"),act));
            }
            if(list.Children.Count==0)list.Put(Empty("没有匹配的软件","调整类型和系列，或手动添加本机程序。"));
        }
        void Change(){
            var t=toolKind==""?null:meta["types"][toolKind];
            var sel=Select(new[]{("","全部系列与方向")}.Concat(t.Keys("order").Select(k=>(k,Family(k)))),toolFamily);
            sub.Content=sel;sel.IsEnabled=t!=null;
            sel.SelectionChanged+=(_,_)=>{toolFamily=sel.Key();Draw();};Draw();
        }
        mode.SelectionChanged+=(_,_)=>{capability=mode.Key();Draw();};
        cat.SelectionChanged+=(_,_)=>{toolKind=cat.Key();toolFamily="";Change();};
        text.TextChanged+=(_,_)=>{query=text.Text;Draw();};
        local.Click+=(_,_)=>{installedOnly=local.IsChecked==true;Draw();};Change();
        var ops=Wrap();
        ops.Put(Btn("Multisim 电路仿真",MultisimDialog,"activity","rose").Gap(0,4,7,5));
        foreach(var (k,name,icon) in new[]{("signals","立创 EDA 信号图","git-fork"),("plate","SOLIDWORKS 零件","box"),("dxf","DXF 板框","layout-grid"),("cube","CubeMX 工程","cpu"),("build","Keil 构建","play")})
            ops.Put(Btn(name,()=>Operation(k),icon).Gap(0,4,7,5));
        return V(PageHead("软件支持","已检测到 "+tools.Count(t=>t.S("path")!="")+" / "+tools.Count+" 款。后台执行需派工授权，文件处理可独立使用。",
            H(Btn("扫描目录",ScanFolders,"folder-open","bare"),Btn("重新扫描",()=>UpdateTools(new{}),"refresh-cw"),Btn("添加软件",()=>Bind(""),"plus","primary").Gap(8))),
            Box(V(Row(null,Txt("工程操作",14,Ink,true),Btn("预览文件",Inspect,"file-text","bare")),ops,
            Desc(workspace==""?"请先在产品工作区中选择文件夹。":workspace)),Paper,14,10,Line),
            Row(H(cat,sub,mode.Gap(0,0,9)),Row(Ui.Icon("search",16,Muted).Gap(0,0,7),text),local).Gap(0,21,0,11),list);
    }
    void ScanFolders(){
        var paths=meta.Keys("scan_roots").ToList();
        var list=V();
        void Draw(){
            list.Children.Clear();
            foreach(var path in paths){
                list.Put(Row(Ui.Icon("folder-open",16,Wine).Gap(0,0,9),Mono(path),
                    Btn("",()=>{paths.Remove(path);Draw();},"x","bare").Hint("移出扫描列表")).Gap(0,5));
            }
            if(paths.Count==0)list.Put(Desc("尚未添加额外目录。"));
        }
        Draw();
        Dialog("扫描目录",V(Desc("自动检查各本地磁盘的常见安装目录、Windows 注册表和系统 PATH。可额外选择软件所在的上级文件夹。"),
            Label("自选目录"),list,Btn("添加目录",()=>{
                if(paths.Count>=8){Notice("最多添加 8 个目录。");return;}
                var d=new Microsoft.Win32.OpenFolderDialog{Title="选择存放工程软件的目录"};
                if(d.ShowDialog(this)!=true)return;
                if(!paths.Contains(d.FolderName,StringComparer.OrdinalIgnoreCase))paths.Add(d.FolderName);
                Draw();
            },"plus").Gap(0,8),Desc("每个目录最多检查 9 层、1 万个文件夹。手动指定的有效程序始终优先。移出目录不会删除文件。"),
            Txt(string.Join("\n",meta.Keys("scan_issues")),12,Wine,false,true)),
            "保存并扫描",()=>UpdateTools(new{scan_roots=paths}),610,"refresh-cw");
    }
    void ToolDetail(JsonNode t){
        var k=t.S("id");
        var profile=meta["profiles"][k];
        var panel=V(Row(null,Txt(profile.S("title"),16,Ink,true,true),Ui.Tag(profile.S("mode"),profile.B("ready"))),
            Desc(profile.S("detail")),Label("程序位置"+(t.S("source")==""?"":"  ·  "+t.S("source"))),Mono(t.S("path")==""?"尚未检测到":t.S("path")),
            t.B("stale")?Txt("原绑定已失效，已尝试自动查找。",13,Wine):null);
        if(profile.S("endpoint")!=""&&profile.S("endpoint")!=t.S("path"))panel.Put(Label("执行方式"),Mono(profile.S("endpoint")));
        if(profile.S("status")=="需配置")panel.Put(Txt("此操作需要补充配置",13,Wine,true));
        if(!profile.B("ready")&&profile.S("override")!="")panel.Put(Desc("原组件路径已失效，可恢复自动查找。"));
        if(!profile.B("ready")&&profile.S("helper")!="")panel.Put(Desc("请指定主程序并检查同一安装目录中的 "+profile.S("helper")));
        if(profile.A("suffixes").Count>0){
            panel.Put(Label("派工输入    "+Join(profile.Keys("suffixes"))),Desc("架构师分配对应文件后，确认派工时可勾选此项。未通过会退回负责人或暂停验收。"));
            if(profile.S("sample")!="")panel.Put(Input(profile.S("sample"),3,4096,true).Gap(0,8));
        }
        var last=LastSample(t);
        if(last!=null)panel.Put(Label("最近"+last.S("kind")+"    "+last.S("time")+"    "+Brief(last.S("name"),30)),Desc(last.S("summary")));
        var actions=Wrap(Btn("指定程序",()=>Bind(k),"folder-open").Gap(0,5,7));
        if(profile.B("ready")&&profile.A("suffixes").Count>0&&k is not ("vscode" or "iar")){
            if(profile.S("sample")!="")actions.Put(Btn("试跑示例",()=>TrySoftware(k),"play","rose").Gap(0,5,7));
            actions.Put(Btn("运行工作区文件",()=>TrySoftware(k,true),"file-code-2").Gap(0,5,7));
            if(last?.B("ok")==true&&last.S("root")==workspace)actions.Put(Btn("查看结果",()=>Reveal(Path.Combine(workspace,last.S("folder"))),"folder-open").Gap(0,5,7));
        }
        if(profile.B("separate")&&t.S("path")!=""){
            actions.Put(Btn("指定执行组件",()=>{
                var helper=Open("执行组件|"+profile.S("helper").Replace('|',';'));
                if(helper!=null)UpdateTools(new{key=k,helper});
            },"settings-2").Gap(0,5,7));
            if(profile.S("override")!="")actions.Put(Btn("恢复自动查找",()=>UpdateTools(new{key=k,helper=""}),"refresh-cw","bare").Gap(0,5,7));
        }
        if(k=="imager")actions.Put(Btn("核对镜像",VerifyImage,"shield-check").Gap(0,5,7));
        if(k is "ssh" or "moba")actions.Put(Btn("设备连接",()=>{Dismiss();Go("devices");},"square-terminal").Gap(0,5,7));
        if(k=="multi"){
            panel.Put(Label("自动化组件"),Desc(meta["multisim"].S("message")),Mono(meta["multisim"].S("python")));
            actions.Put(Btn("绘图并仿真",MultisimDialog,"activity","rose").Gap(0,5,7));
        }
        if(t.S("path")!=""&&k is not ("ssh" or "arm" or "node"))actions.Put(Btn("启动",()=>Launch(k),"arrow-up-right").Gap(0,5,7));
        if(t.B("custom"))actions.Put(Btn("移除绑定",()=>Ask("移除软件绑定？","保留软件和文件。内置软件会重新检测安装路径。","移除",()=>UpdateTools(new{remove=k}),true),"trash-2","danger").Gap(0,5,7));
        if(t.S("path")!=""&&t.A("ext").Count>0&&k is not ("mat" or "viv" or "ren" or "cubeide" or "imager" or "ssh")){
            actions.Put(Btn("打开工程文件",()=>{
                if(workspace==""){Notice("请先选择工作区。");return;}
                var file=Open(dir:workspace);if(file!=null)Launch(k,file);
            },"file-code-2").Gap(0,5,7));
        }
        panel.Put(actions.Gap(0,15),Rule().Gap(0,15,0,9),Desc("适用岗位    "+Roles(t)));
        if(t.A("ext").Count>0)panel.Put(Desc("文件格式    "+Join(t.Keys("ext"))));
        Dialog(t.S("name"),panel,width:695);
    }
    void TrySoftware(string key,bool useFile=false){
        if(workspace==""){Notice("请先设置产品工作区。");return;}
        var filter=string.Join(";",meta["profiles"][key].Keys("suffixes").Select(s=>"*"+s));
        var native=useFile?Open("工程输入|"+filter,workspace):null;
        if(useFile&&native==null)return;
        Run(async()=>{
            Notice("正在运行，结果将保存在工作区的 ToolRuns 文件夹中…");
            var r=await engine.Call(useFile?"software_file":"software_sample",new{key,root=workspace,native});
            meta=await engine.Call("info");if(page=="tools")RefreshPage(Tools());ToolDetail(meta["tools"][key]);
            Notice(r.B("ok")?"已完成    "+r.S("summary"):"未通过    "+r.S("summary"));
        });
    }
    void VerifyImage(){
        if(workspace==""){Notice("请先设置产品工作区。");return;}
        var native=Open("系统镜像|*.img;*.xz;*.zip;*.iso",workspace);if(native==null)return;
        var sha=Input("",1,64);
        Dialog("核对系统镜像",V(Mono(native),Label("镜像发布方提供的 SHA-256"),sha,Desc("只读取文件。不会写入存储卡。")),"核对",()=>Run(async()=>{
            var result=await engine.Call("check_image",new{root=workspace,native,sha=sha.Text});
            Info("镜像校验",result.S("message"));
        }));
    }
    void Bind(string key){
        var native=Open(key=="viv"?"Vivado|vivado.bat":"应用程序|*.exe");
        if(native==null)return;
        if(key!=""){UpdateTools(new{key,native});return;}
        var name=Input(Path.GetFileNameWithoutExtension(native),1,70);
        var role=Select(roleIds.Select(k=>(k,Role(k))));
        var ext=Input();
        var area=Select(new[]{("","按岗位匹配")}.Concat(Families()));
        Dialog("绑定本机软件",V(Mono(native),Label("名称"),name,Label("专业岗位"),role,Label("适用系列或方向"),area,Label("支持的扩展名（用空格分隔）"),ext),
            "添加",()=>UpdateTools(new{native,name=name.Text,role=role.Key(),platform=area.Key(),ext=ext.Text}));
    }
    void UpdateTools(object args)=>Run(async()=>{
        Notice("正在检查安装目录…");
        meta=await engine.Call("tools",args);Dismiss();await Refresh();
        Notice($"检测到 {meta.Map("tools").Count(t=>t.Value.S("path")!="")} 款软件。"+(meta.Keys("scan_issues").Length>0?"部分目录未扫描，请查看「扫描目录」。":""));
    });
    void Launch(string key,string native=null)=>Run(async()=>{
        var r=await engine.Call("open",new{key,native,root=workspace});Dismiss();Notice(r.S("message"));
    });
    void Operation(string fn,string[] vals=null){
        if(workspace==""){Notice("请先设置产品工作区。");return;}
        var area=project??meta;
        string Field(int i,string s)=>vals!=null&&vals.Length>i?vals[i]:s;
        var body=V(Desc("操作目录"),Mono(workspace));
        var args=new Dictionary<string,object>{{"fn",fn},{"root",workspace},{"pid",pid}};
        Action fill=()=>{};
        string title;
        switch(fn){
            case "signals":{
                title="生成立创 EDA 信号图";
                var lines=Input(vals==null?"GND\nVCC\nTX\nRX":string.Join("\n",vals),6,1600);
                var pro=Check("生成专业版工程并校验",meta["tools"]["lc"].S("path")!="");
                var verify=Check("调用编辑器回读副本");
                verify.IsEnabled=pro.IsChecked==true;
                pro.Click+=(_,_)=>verify.IsEnabled=pro.IsChecked==true;
                body.Put(Label("信号名称，每行一个"),lines,pro,verify,Desc("取消专业版选项时生成标准版 JSON 草图。草图只包含导线和网络名称。"));
                fill=()=>{args["signals"]=lines.Text;args["pro"]=pro.IsChecked;args["verify"]=verify.IsEnabled&&verify.IsChecked==true;};break;
            }
            case "build":{
                title="构建 Keil 工程";
                var file=Open("Keil 工程|*.uvprojx;*.uvproj",workspace);if(file==null)return;
                args["native"]=file;body.Put(Label("使用 µVision 构建以下工程"),Mono(file),Desc("只构建可信工程。输出与日志可能写入工程目录。"));break;
            }
            case "cube":{
                title="生成 CubeMX 工程";
                var m=area.A("modules").FirstOrDefault(m=>m.S("family")=="stm32");
                if(m==null){Notice("请在当前项目或默认工作区选择 MCU 下的 STM32 系列。");return;}
                var part=Input(Field(0,m.S("model")),1,70);var name=Input(Field(1,"Board"),1,32);
                var build=Check("完成后调用 Keil 构建");
                body.Put(Label("芯片库完整型号，如 STM32F103C8Tx"),part,Label("英文工程名"),name,build);
                fill=()=>{args["part"]=part.Text;args["name"]=name.Text;args["build"]=build.IsChecked;args["platform"]="stm32";};break;
            }
            default:{
                title=fn=="plate"?"生成 SOLIDWORKS 安装板":"生成 DXF 板框";
                var fields=new Dictionary<string,TextBox>();
                foreach(var (k,label,d) in new[]{("width","宽度","80"),("height","高度","50"),("hole","孔径","3.2"),("margin","孔心到边缘","5"),("thickness","厚度","3")}){
                    if(k=="thickness"&&fn!="plate")continue;
                    var entry=Input(Field(fields.Count,d),1,18);fields[k]=entry;body.Put(Label(label+"  /  mm"),entry);
                }
                fill=()=>{foreach(var kv in fields)args[kv.Key]=kv.Value.Text;};break;
            }
        }
        body.Put(Desc("请先核对参数。运行期间请保持 Rosette 开启。").Gap(0,15));
        Dialog(title,body,"确认运行",()=>Run(async()=>{
            fill();Notice("正在执行工程操作…");
            var r=await engine.Call("operation",args);await Refresh();Info(title,r.S("message"));
        }),550,"play");
    }
}
