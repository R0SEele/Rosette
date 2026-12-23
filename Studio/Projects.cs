using Microsoft.Win32;
using System.Text.Json;

namespace Rosette;

public partial class Shell {
    JsonArray nodes=>project.A("nodes");
    IEnumerable<JsonNode> workers=>nodes.Where(n=>n.A("paths").Count!=0);
    static string Join(IEnumerable<string> xs)=>string.Join("、",xs.Where(s=>!string.IsNullOrWhiteSpace(s)));
    void Act(string op,string task="",string note="",object notes=null,string[] affected=null,JsonNode item=null,object images=null,bool? localTools=null,bool collaboration=false,object dependencies=null,bool compatibility=false,string scope=null,object requiredChecks=null,bool runtime=false){
        var key=item==null?pid:item.S("id");
        var rev=item==null?revision:item.I("rev");
        Run(async()=>{
            var payload=new{op,id=key,rev,runtime,confirmed_runtime=runtime,task,note,notes,affected,collaboration,dependencies,compatibility,scope,required_checks=requiredChecks,images=images??new{},confirmed=op=="purge",run_tools=localTools??project.B("run_tools")};
            try{
                if(images!=null)await Task.Run(()=>engine.Call("action",payload));
                else await engine.Call("action",payload);
            }
            catch{
                if(op=="approve"&&requiredChecks is Dictionary<string,object> checks&&checks.ContainsKey("multi")){
                    var current=await engine.Call("state?id="+key);
                    if(current["project"].I("rev")==rev)throw;
                }
                if(op!="answer"){Dismiss();await Refresh();}throw;
            }
            Dismiss();ClearSkillEdits();
            if(op=="trash"&&key==pid){page="home";await Refresh(true,"");}
            else if(op=="restore"){page="flow";await Refresh(true,key);}
            else await Refresh();
            if(op=="trash")Notice("项目已移至回收站。");
            if(op=="purge")Notice("已永久删除项目记录和历史快照。");
        });
    }
    void TrashDialog(JsonNode p){
        if(p.S("status") is "planning" or "working" or "stopping"){Notice("请先在画布暂停项目，等任务停止后再删除。");return;}
        Ask("移至回收站？","将「"+p.S("title")+"」移至回收站。可随时恢复，工作区文件会保留。","移至回收站",()=>Act("trash",item:p),true);
    }
    FrameworkElement Bin(){
        var ids=trash.Select(p=>new{id=p.S("id"),rev=p.I("rev")}).ToArray();
        const string warning="项目记录、任务内容和历史快照将永久删除。工作区里的源文件、交付和已安装技能会保留。";
        var p=V(PageHead("回收站","共 "+ids.Length+" 个项目。恢复后可继续协作。",ids.Length==0?null:
            Btn("清空回收站",()=>Ask("永久删除全部 "+ids.Length+" 个项目？",warning,"确认清空",()=>Run(async()=>{
                await engine.Call("empty_trash",new{items=ids,confirmed=true});Dismiss();await Refresh();Notice("回收站已清空。");
            }),true),"trash-2","danger")));
        if(ids.Length==0)p.Put(Empty("回收站是空的","已删除的项目会先存放在这里。"));
        foreach(var n in trash){
            p.Put(ListItem("folder",n.S("title"),"移入时间    "+n.When("trashed")+"    ·    "+State(n.S("status")),
                H(Btn("恢复",()=>Act("restore",item:n),"archive-restore"),Btn("永久删除",()=>
                    Ask("永久删除「"+n.S("title")+"」？",warning,"确认永久删除",()=>Act("purge",item:n),true),"trash-2","danger").Gap(8))));
        }
        return p;
    }
    void DeleteNode(JsonNode n){
        var keys=new HashSet<string>{n.S("id")};
        foreach(var unit in workers)if(unit.Keys("depends").Any(keys.Contains))keys.Add(unit.S("id"));
        if(keys.Count==workers.Count()){
            Ask("全部任务都会受影响","该任务是其他所有任务的前置条件。你可以删除整个项目，或保留项目并调整方案。","删除整个项目",()=>TrashDialog(project),true);return;
        }
        var titles=workers.Where(u=>keys.Contains(u.S("id"))).Select(u=>u.S("id")+"    "+u.S("title"));
        Ask("删除任务及其下游任务？",string.Join("\n",titles)+"\n\n将重新计算审查范围，保留工作区原文件。下一次派工前可撤销。","删除 "+keys.Count+" 个任务",()=>{selected="";Act("remove_task",n.S("id"),affected:keys.ToArray());},true);
    }
    void Approve()=>Run(async()=>{
        var current=pid;var rev=revision;
        var data=await engine.Call("skills",new{id=pid});
        if(current!=pid||rev!=revision||page!="flow")return;
        ApprovalForm(data);
    });
    void ApprovalForm(JsonNode data){
        var editors=new Dictionary<string,TextBox>();
        var extra=new Dictionary<string,Dictionary<string,CheckBox>>();
        var shared=Check("共享工程与独立会话",true);
        shared.Tag="collaboration";
        var p=V(Row(null,Txt(project["quality"].S("target"),17,Ink,true,true),Ui.Tag(workers.Count()+" 项任务")),
            Label("验收要求"),Fold(project.S("acceptance"),200),
            Label("接口约定"),Fold(project.S("contract"),200),
            Section("模块、模型与交付文档",DesignSummary()).Gap(0,12));
        var allowRun=Check("允许本机运行此工程的测试入口",false);
        if(project.A("cases").Count>0){
            p.Put(Section("固定输入与预期结果",CasesView(),true).Gap(0,14),
                Box(V(allowRun,Desc("仅限可信源码。将以当前账户权限执行，独立临时目录不能隔离系统资源。授权持续 2 小时，适用于本轮自动返工。")),Paper,12,8,Line).Gap(0,10));
        }
        p.Put(Section("逐项验收与接口",CriteriaView(false)).Gap(0,12));
        p.Put(Box(V(shared,Desc("每人只改自己的副本。下游先读前置文件，有疑问先向原作者核实。"),
            Txt("快照存入工作区 RosetteProjects，会话由本机 Codex 保存。关闭后按文件分批交付。",13,Muted,false,true)),Paper,14,9,Line).Gap(0,12));
        var local=Check("允许本机运行 XSim 和高云构建",!project.B("adopted"));
        bool hdl=workers.Any(n=>n.S("role")=="fpga"||n.Keys("paths").Any(k=>k.EndsWith(".v",StringComparison.OrdinalIgnoreCase)));
        var paths=workers.SelectMany(n=>n.Keys("paths")).Select(k=>k.ToLowerInvariant()).ToList();
        bool c=paths.Any(k=>k.StartsWith("firmware/")&&k.EndsWith(".c"));
        bool js=paths.Any(k=>k.EndsWith(".js")||k.EndsWith(".mjs")||k.EndsWith(".cjs"));
        bool verilog=paths.Any(k=>k.EndsWith(".v")||k.EndsWith(".sv"));
        var cpu=Select(new[]{("","不要求编译")}.Concat(new[]{"m0","m0plus","m3","m4","m7","m23","m33"}.Select(k=>("cortex-"+k,"Cortex-"+k.ToUpperInvariant().Replace("PLUS","+")))),project["required_checks"].S("arm")).Wide(162);
        cpu.Tag="arm-target";
        var syntax=Check("要求通过 JavaScript 语法检查",project["required_checks"].B("node"));
        var sim=Check("要求 XSim 测试台全部通过",project["required_checks"].B("viv"));
        void Option(string key,string title,FrameworkElement input){
            var path=meta["checks"].S(key);
            p.Put(Row(null,input.Mid(),Ui.Tag(path==""?title+" 未检测到":title+" 已发现",path!="").Hint(path)).Gap(0,10));
        }
        p.Put(Label("自动检查与修复"),Desc("发现错误会交回负责人，最多自动修复 5 轮。仅重做受影响的任务。"));
        if(c||js||hdl)p.Put(Desc("选定的必检项缺少工具或未通过时，项目无法验收。请只启用可信工具。"));
        if(c){
            Option("arm","Arm Compiler",H(Txt("固件 C 编译",14,Ink,true),cpu.Gap(12)));
            p.Put(Desc("按指定内核逐个编译 C 文件。链接、生成固件和烧录需另行完成。"));
        }
        if(js)Option("node","Node.js",syntax);
        var engineering=new Dictionary<string,List<(string path,CheckBox option)>>();
        foreach(var (key,profile) in meta.Map("profiles")){
            var inputs=workers.SelectMany(t=>t.Keys("paths")).Where(path=>profile.Keys("suffixes").Any(s=>path.EndsWith(s,StringComparison.OrdinalIgnoreCase))).ToList();
            var tool=meta["tools"][profile.S("parent")!=""?profile.S("parent"):key];
            var requested=project.A("modules").Any(m=>tool.Keys("aliases").Append(tool.S("name")).Contains(m.S("tool"),StringComparer.OrdinalIgnoreCase));
            if(inputs.Count==0){
                if(requested&&profile.A("suffixes").Count>0)p.Put(Txt(tool.S("name")+" 未匹配到 "+Join(profile.Keys("suffixes"))+"，本轮不会执行「"+profile.S("title")+"」。如需自动执行，请重新规划。",13,Wine,false,true).Gap(0,8));
                continue;
            }
            bool unique=inputs.Any(name=>meta.Map("profiles").Count(x=>x.Value.Keys("suffixes").Any(s=>name.EndsWith(s,StringComparison.OrdinalIgnoreCase)))==1);
            bool specialized=key is not ("py" or "mat" or "spice");
            var status=Ui.Tag(profile.S("status"),profile.B("ready"));
            var panel=V(Row(null,Txt(profile.S("title")+"    ·    "+tool.S("name"),14,Ink,true,true),status),
                Desc(profile.S("detail")),profile.B("ready")?null:Txt("缺少组件，勾选后会暂停验收。请在软件支持页配置。",12,Wine,false,true));
            engineering[key]=new();
            foreach(var input in inputs){
                bool selected=project["required_checks"].Keys(key).Contains(input)||(!project.B("adopted")&&(requested||specialized&&unique&&profile.B("ready")));
                var option=Check(Brief(input,56),selected).Hint(input);
                option.Tag="tool-"+key;
                engineering[key].Add((input,option));
                panel.Put(option.Gap(0,6));
            }
            p.Put(Box(panel,Paper,12,8,Line).Gap(0,9));
        }
        var circuits=workers.SelectMany(t=>t.Keys("paths").Where(k=>k.EndsWith(".cir",StringComparison.OrdinalIgnoreCase))
            .Select(path=>(path,proposal:t["circuit_proposal"]))).ToList();
        var tests=new Dictionary<string,Func<object>>();
        var required=project.A("modules").Any(m=>m.S("tool").Contains("multisim",StringComparison.OrdinalIgnoreCase));
        bool named=project.S("goal").Contains("multisim",StringComparison.OrdinalIgnoreCase);
        var multi=Check("运行 Multisim 并核对电压",required||(!project.B("adopted")&&named)||project["required_checks"]?["multi"]!=null);
        if(circuits.Count>0){
            multi.IsEnabled=!required;
            Option("multi","Multisim 接口",multi);
            var panel=V(Desc("本机生成 .ms14 并检查引脚，按以下条件独立复测。超出范围会自动退回，缺少工具时暂停验收。"));
            foreach(var item in circuits){
                var profile=VoltageTest(project["required_checks"]?["multi"]?[item.path]??item.proposal,circuit:item.path);
                tests[item.path]=profile.read;
                panel.Put(Box(V(Mono(item.path),profile.view),Paper,12,9,Line).Gap(0,6));
            }
            void ToggleTests()=>panel.Visibility=multi.IsChecked==true?Visibility.Visible:Visibility.Collapsed;
            multi.Click+=(_,_)=>ToggleTests();ToggleTests();p.Put(panel);
        }
        if(hdl){
            p.Put(local.Gap(0,10),Desc("仅处理受支持的工程。高云位流和时序需人工核对，软件不会烧录开发板。"));
            if(verilog)Option("viv","XSim",sim);
            sim.Checked+=(_,_)=>local.IsChecked=true;
            local.Unchecked+=(_,_)=>sim.IsChecked=false;
        }
        Dictionary<string,object> Required(){
            var checks=new Dictionary<string,object>();
            foreach(var (key,choices) in engineering){
                var selected=choices.Where(x=>x.option.IsChecked==true).Select(x=>x.path).ToArray();
                if(selected.Length>0)checks[key]=selected;
            }
            if(c&&cpu.Key()!="")checks["arm"]=cpu.Key();
            if(js&&syntax.IsChecked==true)checks["node"]=true;
            if(verilog&&sim.IsChecked==true)checks["viv"]=true;
            if(tests.Count>0&&multi.IsChecked==true)checks["multi"]=tests.ToDictionary(k=>k.Key,k=>k.Value());
            return checks;
        }
        var readiness=V();
        p.Put(Row(null,Label("环境核对"),Btn("检查所选环境",()=>Run(async()=>{
            var report=await engine.Call("preflight",new{id=pid,rev=revision,required_checks=Required(),run_tools=hdl&&local.IsChecked==true});
            readiness.Children.Clear();readiness.Put(EnvironmentReport(report));readiness.BringIntoView();
        }),"refresh-cw")),readiness);
        var enabled=data.A("items").Where(s=>s.B("enabled")).ToList();
        var summary=Join(enabled.Select(s=>s.S("title")+(s.S("source")=="official"&&s.S("status")=="missing"?"（联网下载）":"")));
        p.Put(Label("本轮技能"),Desc(summary==""?"未选择技能":summary));
        foreach(var n in workers){
            var note=Input(n.S("note"),1,1200);editors[n.S("id")]=note;
            p.Put(Rule().Gap(0,13),Label(n.S("id")+"   "+Role(n.S("role"))+"   /   "+n.S("title")),Fold(n.S("brief"),165),
                Mono(Join(n.Keys("paths"))),Fold("验收    "+n.S("check"),165));
            var inputs=extra[n.S("id")]=new();
            var options=Wrap();
            foreach(var source in workers.TakeWhile(x=>x!=n)){
                var id=source.S("id");
                bool planned=n.Keys("depends").Contains(id);
                var option=Check(id+"  "+Brief(source.S("title"),16),planned).Hint(Join(source.Keys("paths")));
                option.IsEnabled=!planned;
                option.Tag="input:"+n.S("id")+":"+id;
                if(!planned)inputs[id]=option;
                options.Put(option.Gap(0,6,15,5));
            }
            if(options.Children.Count>0)p.Put(Txt("前置成果    已规划的依赖保留，可补选",12,Muted).Gap(0,8),options);
            p.Put(Txt("派工备注（可选）",12,Muted).Gap(0,5,0,5),note);
        }
        var submit=Btn("查看技能选择",()=>{Dismiss();Go("skills");},"puzzle","bare");
        p.Put(Row(null,Desc(project.B("skill_auto")?"派工前自动安装已选技能，部分技能需联网下载。":"派工前检查所选技能，缺失时会停止派工。"),submit).Gap(0,12));
        Dialog("确认分工与交付",p,"确认派工",()=>Act("approve",notes:editors.ToDictionary(e=>e.Key,e=>e.Value.Text),localTools:hdl&&local.IsChecked==true,requiredChecks:Required(),
            runtime:allowRun.IsChecked==true,collaboration:shared.IsChecked==true,dependencies:extra.ToDictionary(k=>k.Key,k=>k.Value.Where(x=>x.Value.IsChecked==true).Select(x=>x.Key).ToArray())),700,"play");
    }
    void Improve(){
        var note=Input("",5,2000);
        Dialog("优化功能",V(Label("希望产品有哪些变化？"),note,
            Desc("只需要描述使用效果。架构师会分配给相应工程师，并在修改后复审。已保存的上一版交付会保留。")),
            "开始优化",()=>{
                if(string.IsNullOrWhiteSpace(note.Text)){Notice("请先描述希望优化的功能。");return;}
                Act("improve",note:note.Text);
            },610,"play");
    }
    void ContinueRepair(){
        var input=project["hold"].S("kind")=="input";
        var desc=project["hold"].S("message");
        var note=Input("",4,2000);
        bool hdl=project["quality"].S("level")!="source"||workers.Any(t=>t.S("role")=="fpga");
        var local=Check("启用 XSim 仿真和高云自动构建（如适用）",project.B("run_tools"));
        Dialog(input?"补充工程资料":"继续自动修复",V(
            desc==""?null:Fold(desc,220),Label(input?"补充资料":"补充要求（可选）"),note,
            hdl?local.Gap(0,12):null,
            Desc("沿用当前模型和已完成的工作，继续集成和复审。最多再修复 5 轮，随时可暂停。")),
            "继续执行",()=>{
                if(input&&string.IsNullOrWhiteSpace(note.Text)){Notice("请补充所需的资料。");return;}
                Act("repair",note:note.Text,localTools:hdl&&local.IsChecked==true);
            },600,"play");
    }
    void ReturnTask(bool replan,string key=""){
        var issues=project["quality"].A("issues");
        if(key=="")key=issues.FirstOrDefault().S("task");
        var pick=Select(workers.Select(n=>(n.S("id"),n.S("id")+"    "+n.S("title"))),key);
        string Suggest()=>replan?"请保留既定交付目标，补足缺失项并追问关键资料。"+Join(project["quality"].Keys("missing")):
            string.Join("\n\n",issues.Where(a=>a.S("task")==pick.Key()).Select((a,i)=>$"{i+1}. "+Brief(a.S("reason"),90)+"\n"+a.S("fix")));
        var reason=Input("",7,2000);
        void Fill(){var s=Suggest();reason.Text=s.Length<=2000?s:s[..(char.IsHighSurrogate(s[1979])?1979:1980)]+"…（完整意见随任务附送）";}
        Fill();
        var drafts=new Dictionary<string,string>();var last=pick.Key();
        pick.SelectionChanged+=(_,_)=>{drafts[last]=reason.Text;last=pick.Key();if(drafts.TryGetValue(last,out var saved))reason.Text=saved;else Fill();};
        Dialog(replan?"重新制定方案":"退回任务",V(replan?null:pick,Label("修改要求"),reason,
            Desc(replan?"架构师会重新规划，新的方案仍需你确认。":"将重新执行此任务、依赖它的下游任务和审查。工作区保留上一轮交付。")),
            replan?"重新规划":"退回并执行",()=>{if(reason.Text.Trim()==""){Notice("请填写修改要求。");return;}Act(replan?"replan":"revise",pick.Key(),reason.Text);});
    }
    void Overview(){
        var p=V(Label("项目目标"),Fold(project.S("goal"),240),Label("产品工作区"),Mono(workspace),DesignSummary());
        foreach(var (k,label) in new[]{("contract","接口约定"),("acceptance","验收要求"),("materials","补充约束")})
            if(project.S(k)!="")p.Put(Label(label),Fold(project.S(k),220));
        foreach(var item in project.A("supplements"))p.Put(Label("补充要求"),Fold(item.S(),180));
        foreach(var r in project.A("references"))p.Put(Label(r.S("name")),Fold(r.S("body"),170));
        Dialog(project.S("title"),p,"复制项目配置",()=>Create(source:project),680,"copy");
    }
    void Export(){
        var d=new SaveFileDialog{Filter="ZIP 压缩文件|*.zip",FileName=(project["quality"].B("can_accept")?"Rosette-":"Rosette-草稿-")+pid[..8]+".zip",DefaultExt=".zip",OverwritePrompt=true};
        if(d.ShowDialog(this)!=true)return;
        Run(async()=>{await engine.Call("export",new{id=pid,native=d.FileName});Notice("项目文件与报告已导出。");});
    }
    FrameworkElement Files(){
        bool ready=project.S("status") is "ready" or "changes" or "done";
        var docs=SelectedDocuments(project).ToList();
        var p=V(PageHead("交付文件",project.S("title"),H(Btn("选择文档",EditDocuments,"file-text"),
            ready?Btn(project["quality"].B("can_accept")?"导出 ZIP":"导出草稿",Export,"file-down","primary").Gap(9):null)));
        p.Put(ProductStatus(),DiagnosticStrip().Gap(0,0,0,14));
        if(ready)p.Put(Row(null,Desc(project.S("delivery")==""?"当前选择尚未保存到工作区":project.S("delivery")),
            H(project.S("delivery")==""?null:Btn("打开目录",()=>Reveal(project.S("delivery")),"folder-open"),Btn("另存一份",()=>Run(async()=>{
                await engine.Call("publish",new{id=pid});await Refresh();Notice("新副本已保存到产品工作区。");
            }),"copy").Gap(8))).Gap(0,0,0,17));
        var evidence=project["validation"]?["evidence"]?["multi"];
        if(ready&&evidence.B("passed")){
            p.Put(Label("Multisim 原理图与仿真数据"),Rule());
            int i=0;
            foreach(var unit in evidence.A("results")){
                var dir="Multisim/"+(++i).ToString("D2");
                var output=project.S("delivery");
                var file=Path.Combine(output,dir,"circuit.ms14");
                p.Put(ListItem("activity",dir+"/circuit.ms14",unit.S("path")+"   ·   "+unit.S("summary"),
                    H(Btn("查看仿真",()=>Dialog("仿真结果",SimulationResult(unit),width:640),"activity"),
                      output==""?null:Btn("打开原理图",()=>Launch("multi",file),"arrow-up-right","rose").Gap(7))));
            }
        }
        var results=project["validation"].Map("evidence").Where(e=>e.Value.B("passed")&&meta["profiles"]?[e.Key].A("suffixes").Count>0).ToList();
        if(ready&&results.Count>0){
            p.Put(Label("工程工具输出"),Rule());
            foreach(var (key,entry) in results){
                int index=0;
                foreach(var unit in entry.A("results")){
                    var folder=Path.Combine("Engineering",key,(++index).ToString("D2"));
                    string dest=project.S("delivery")==""?Path.Combine(workspace,unit.S("folder")):Path.Combine(project.S("delivery"),folder);
                    var items=unit.Map("hashes").Select(i=>i.Key).Where(s=>s!="verification.json").ToList();
                    string title=meta["profiles"][key].S("title")+"    ·    "+unit.S("path");
                    p.Put(ListItem("file-code-2",title,unit.S("summary")+(items.Count==0?"":"\n"+Join(items)),Btn("结果目录",()=>Reveal(dest),"folder-open")));
                }
            }
        }
        p.Put(Label("交付文档  ·  "+docs.Count+" 份"),Rule());
        if(docs.Count==0)p.Put(Desc("本轮只交付工程文件。可在右上角选择所需文档。").Gap(0,12));
        foreach(var (id,layout) in docs){
            var doc=DocType(id);
            var label=JsonNode.DeepEquals(layout,meta["templates"][id])?"标准版":layout.S("name");
            p.Put(ListItem("file-text",doc.S("name"),doc.S("path")+"   ·   "+label,
                ready?Btn("预览文档",()=>PreviewDocument(id),"file-text"):Ui.Tag("待审查后生成")));
        }
        p.Put(Label("工程文件  ·  "+workers.Sum(n=>n.A("paths").Count)+" 项").Gap(0,23,0,8),Rule());
        if(!workers.Any())p.Put(Empty("等待分工","架构师制定方案后，这里会列出文件归属。"));
        foreach(var n in workers){
            var files=n["result"].A("files");
            foreach(var path in n.Keys("paths")){
                var file=files.FirstOrDefault(f=>f.S("path")==path);
                p.Put(ListItem("file-code-2",path,Role(n.S("role"))+"   ·   "+n.S("title"),file==null?Ui.Tag("等待交付"):
                    Btn("查看内容",()=>PreviewText("交付预览",path,file.S("content"),ask:()=>Discuss(project,n.S("role"),path)),"file-text")));
            }
        }
        return p;
    }
    StackPanel historyList;
    TextBlock historyCount;
    FrameworkElement HistoryRow(JsonNode e){
        var task=e.S("task");
        return V(Row(H(Mono(e.When("time")).Wide(130),Txt(task==""?"项目":task,12,Wine,true).Wide(65)),Txt(e.S("msg"),13,Ink,false,true)).Gap(0,13,0,13),Rule());
    }
    string CountText()=>project.S("title")+"    /    最近 "+project.A("events").Count+" 条";
    FrameworkElement History(){
        historyList=V();historyCount=Desc(CountText());
        foreach(var e in project.A("events"))historyList.Put(HistoryRow(e));
        return V(Row(null,V(Txt("运行记录",23,Ink,true),historyCount),Btn("项目要求",Overview,"clipboard-list")).Gap(0,0,0,22),historyList);
    }
    void AppendHistory(JsonNode before){
        var events=project.A("events");
        int added=Math.Min(events.Count,revision-before.I("rev"));
        var view=Body.Content as ScrollViewer;
        var y=view?.VerticalOffset??0;
        if(added<0||added==events.Count){RefreshPage(History());return;}
        for(int i=added-1;i>=0;i--)historyList.Children.Insert(0,HistoryRow(events[i]));
        while(historyList.Children.Count>events.Count)historyList.Children.RemoveAt(historyList.Children.Count-1);
        historyCount.Text=CountText();
        if(y>0&&added>0){
            historyList.UpdateLayout();
            view.ScrollToVerticalOffset(y+historyList.Children.OfType<FrameworkElement>().Take(added).Sum(e=>e.ActualHeight));
        }
    }
}
