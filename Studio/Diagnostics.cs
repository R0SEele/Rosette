namespace Rosette;
public partial class Shell {
    static string ProjectState(JsonNode p)=>p.S("status") switch{
        "working" when p.S("stage")!=""=>State(p.S("stage")),
        "changes" or "ready" when p.S("summary")!=""=>p.S("summary"),_=>State(p.S("status"))};

    FrameworkElement DiagnosticStrip(){
        var q=project["quality"];
        return Box(Row(null,V(Txt(q.S("summary"),14,q.B("can_accept")?Ink:Wine,true,true),Desc("目标 · "+q.S("target"))),
            H(Btn("交付检查",()=>Diagnostics(project),"shield-check"),Btn("询问工程师",()=>Discuss(project),"send","rose").Gap(7))),Paper,13,9,Line);
    }
    void InspectPackage(string file=null){
        file??=Open("Rosette 交付包|*.zip");
        if(file==null)return;
        Run(async()=>Diagnostics(await engine.Call("inspect_zip",new{native=file})));
    }
    void AdoptPackage(JsonNode data){
        var folder=RootPicker(meta.S("root"));
        Dialog("接手修复",V(Txt(data.S("title"),16,Ink,true),Label("新项目工作区"),folder.widget,
            Desc("只复制清单内的文本源码和必要的项目记录。原 ZIP 保持不变，原位流与验收结论不会沿用。"),
            Desc("创建后先核对分工。确认派工才会将代码交给本机 Codex 并使用模型额度。")),
            "建立修复副本",()=>Run(async()=>{
                var r=await engine.Call("adopt",new{id=data.S("id"),workspace=folder.field.Text});
                Dismiss();page="flow";asList=data.A("nodes").Count>=6;await Refresh(true,r.S("id"));
            }),610,"folder-open");
    }
    void Diagnostics(JsonNode data,string focus=""){
        var q=data["quality"];bool external=q.B("external");
        var tasks=data.A("nodes");
        var issues=q.A("issues").Where(i=>focus is "" or "review"||i.S("task")==focus).ToList();
        var panel=V();
        bool done=data.S("status") is "changes" or "ready";
        var main=Box(Row(null,V(Txt(q.S("summary"),16,q.B("can_accept")?Ink:Wine,true,true),
            Desc((external?"外部交付包 · 只读   /   ":"")+q.S("target"))),
            Btn("询问工程师",()=>Discuss(data,"review",focus),"send","primary")),Paper,15,10,Line);
        panel.Put(main);
        var hold=data["hold"];
        if(hold.S("message")!=""){
            var detail=V(Txt("下一步",15,Wine,true),Fold(hold.S("message"),190));
            if(done&&!external){
                var action=hold.S("kind");
                var actions=Wrap();
                if(action=="tool")actions.Put(Btn("配置工程软件",()=>{Dismiss();Go("tools");},"settings-2","rose").Gap(0,0,9));
                if(action=="build")actions.Put(Btn("核对位流和报告",AttachBuild,"folder-open","rose").Gap(0,0,9));
                actions.Put(Btn(action=="input"?"补充资料":action=="build"?"重试构建":"继续检查",ContinueRepair,"play"));
                detail.Put(actions.Gap(0,8));
            }
            panel.Put(Box(detail,Pale,14,9).Gap(0,12));
        }
        if(external)panel.Put(Btn("接手修复",()=>AdoptPackage(data),"play","primary").Gap(0,10));
        if(done&&hold==null)panel.Put(Btn("手动退回任务",()=>ReturnTask(false),"undo-2","bare").Gap(0,6));
        if(data["validation"].A("checks").Count>0||data["validation"].Map("evidence").Any()){
            var evidence=V();
            foreach(var item in data["validation"].A("checks"))evidence.Put(Desc(item.S()));
            foreach(var (key,entry) in data["validation"].Map("evidence")){
                var name=key switch{"node"=>"JavaScript","arm"=>"Arm C · "+entry.S("setting"),"multi"=>"Multisim","viv"=>"XSim",_=>meta["profiles"]?[key]?.S("title")??key};
                evidence.Put(Label(name+"    "+(entry.B("passed")?"已通过":"未通过")));
                if(entry.S("error")!="")evidence.Put(Desc(entry.S("error")));
                foreach(var unit in entry.A("results")){
                    if(key=="multi"){
                        evidence.Put(Mono(unit.S("path")).Gap(0,10),SimulationResult(unit).Gap(0,6));
                        continue;
                    }
                    var ok=unit.I("exit")==0;
                    evidence.Put(Row(null,Mono(unit.S("path")),Ui.Tag(ok?"通过":"退出码 "+unit.I("exit"),ok)).Gap(0,6));
                    if(unit.S("summary")!="")evidence.Put(Desc(unit.S("summary")));
                    if(unit.S("folder")!=""&&workspace!=""){
                        var resultDir=Path.Combine(workspace,unit.S("folder"));
                        evidence.Put(Btn("打开结果目录",()=>Reveal(resultDir),"folder-open","bare"));
                    }
                    if(unit.S("object_sha256")!="")evidence.Put(Mono("目标文件 SHA-256   "+unit.S("object_sha256")));
                }
            }
            if(data["validation"].S("revision")!="")evidence.Put(Label("本轮源码 SHA-256"),Mono(data["validation"].S("revision")));
            panel.Put(Section("本机验证记录   ·   "+data["validation"].A("checks").Count+" 项",evidence,hold==null&&issues.Count==0).Gap(0,13));
        }
        if(issues.Count>0){
            panel.Put(Row(null,Txt("审查问题    "+issues.Count,15,Ink,true),focus is "" or "review"?null:Btn("查看全部",()=>Diagnostics(data),"list","bare")).Gap(0,10,0,8));
            foreach(var group in issues.GroupBy(i=>i.S("task"))){
                var id=group.Key;
                var node=tasks.FirstOrDefault(n=>n.S("id")==id);var role=node.S("role");
                var actions=H();
                if(!external&&node!=null){
                    actions.Put(Btn("定位",()=>{Dismiss();selected=id;hideDetails=false;page="flow";Render();},"workflow","bare"));
                    if(done)actions.Put(Btn("退回修改",()=>ReturnTask(false,id),"undo-2","rose"));
                }
                if(node!=null)actions.Put(Btn("问负责人",()=>Discuss(data,role,id),"send").Gap(6));
                panel.Put(Row(null,Txt(id+"  ·  "+Role(role),14,Wine,true),actions).Gap(0,4,0,5));
                int i=0;
                foreach(var issue in group){
                    var details=V();
                    var item=new Expander{Header=Txt(++i+".  "+Brief(issue.S("reason"),60),13.5,Ink,false,true),Content=details};
                    item.Expanded+=(_,_)=>{
                        if(details.Children.Count!=0)return;
                        var links=Wrap();
                        var mentioned=issue.S("reason")+" "+issue.S("fix");
                        foreach(var owner in tasks)
                        foreach(var path in owner.Keys("paths")){
                            var name=Path.GetFileName(path);
                            if(string.IsNullOrWhiteSpace(name)||!System.Text.RegularExpressions.Regex.IsMatch(mentioned,
                                @"(?<![A-Za-z0-9_])"+System.Text.RegularExpressions.Regex.Escape(name)+@"(?![A-Za-z0-9_])"))continue;
                            var file=owner["result"].A("files").FirstOrDefault(f=>f.S("path")==path);
                            if(file==null&&(!external||!data.Keys("files").Contains(path)))continue;
                            links.Put(Btn(Path.GetFileName(path),()=>Run(async()=>{
                                var body=file==null?(await engine.Call("zip_file",new{id=data.S("id"),name=path})).S("body"):file.S("content");
                                PreviewText("相关文件",path,body,()=>Diagnostics(data,focus),()=>Discuss(data,owner.S("role"),path));
                            }),"file-code-2","rose").Gap(0,3,6,3));
                        }
                        details.Put(Reading(issue.S("reason"),220),links,Label("建议修复"),Reading(issue.S("fix"),220),
                          Btn("复制问题与建议",()=>{Clipboard.SetText(issue.S("reason")+"\n"+issue.S("fix"));Notice("已复制。");},"copy","bare"));
                    };
                    panel.Put(item.Gap(0,5,0,6),Rule());
                }
            }
        }
        foreach(var n in tasks.Where(n=>n.S("error")!=""))panel.Put(Label(n.S("id")+" · "+Role(n.S("role"))+"执行出错"),Fold(n.S("error")));
        if(q.A("checks").Count>0){
            panel.Put(Txt("交付核对",15,Ink,true).Gap(0,20,0,6));
            foreach(var check in q.A("checks")){
                var ok=check.B("ok");
                panel.Put(Row(Ui.Tag(check.S("tool")!=""?(ok?"已通过":"未通过"):ok?"已找到":check.B("required")?"缺少":"可选",ok).Gap(0,0,12),
                    V(Txt(check.S("label"),13.5,Ink,true),ok?null:Desc(check.S("fix")))).Gap(0,7,0,7),Rule());
            }
            if(q.A("checks").Any(c=>c.S("tool")==""))panel.Put(Desc("请人工核对板卡型号、顶层、引脚和时序。实机未验证。"));
            if(!external&&q.S("level")=="flash"&&data.S("status")=="ready"&&hold.S("kind")!="build"){
                if(q.A("checks").Take(4).All(c=>c.B("ok")))
                    panel.Put(Btn(data["build"]!=null?"重新关联构建":"关联高云构建",AttachBuild,"folder-open").Gap(0,10));
                if(data["build"]!=null)panel.Put(Desc(data["build"].S("source")));
            }
        }
        if(done)panel.Put(Btn("交给架构师重新规划",()=>ReturnTask(true),"refresh-cw").Gap(0,14));
        if(q.S("pending")!="")panel.Put(Label("仍需验证"),Fold(q.S("pending"),150));
        if(external){
            panel.Put(Label("包内文件 · 可预览的文本"));
            foreach(var name in data.Keys("files").OrderByDescending(s=>IsMarkdown(s))){
                panel.Put(Tap(Row(null,Txt(name,13),Ui.Icon("chevron-right",14,Muted)),()=>Run(async()=>{
                    var r=await engine.Call("zip_file",new{id=data.S("id"),name});
                    var owner=tasks.FirstOrDefault(n=>n.Keys("paths").Contains(name));
                    PreviewText("交付包预览",name,r.S("body"),()=>Diagnostics(data),()=>Discuss(data,owner?.S("role")??"lead",name));
                }),pad:9),Rule());
            }
        }
        Dialog(external?"交付包诊断":"交付检查",panel,width:790);
    }
    void AttachBuild()=>AttachModuleBuild("");
    void AttachModuleBuild(string selected){
        var modules=project["quality"].A("modules").Where(m=>m.S("target")=="flash").OrderBy(m=>m.B("verified")).ToList();
        if(modules.Count==0){Notice("此项目没有高云位流目标");return;}
        var module=Select(modules.Select(m=>(m.S("id"),m.S("id")+"   "+m.S("name")+(m.B("verified")?" · 已关联":""))),selected==""?modules[0].S("id"):selected);
        JsonNode Candidate()=>project["build_candidates"]?[module.Key()]??(modules.Count==1?project["build_candidate"]:null);
        var fs=Input(Candidate().S("bitstream"),1,600,true);var report=Input(Candidate().S("timing"),1,600,true);
        var confirmed=Check("我已确认文件来自本轮源码、器件和约束，已检查时序并满足要求");
        module.SelectionChanged+=(_,_)=>{confirmed.IsChecked=false;fs.Text=Candidate().S("bitstream");report.Text=Candidate().S("timing");};
        FrameworkElement Choose(TextBox box,string filter)=>Row(null,box,Btn("选择",()=>{
            box.Text=Open(filter,workspace)??box.Text;
        },"folder-open").Gap(8));
        Dialog("关联高云构建",V(Label("目标模块"),module,Desc(Candidate()==null?"使用本轮工程在高云工具中构建，选择工作区内新生成的位流与时序报告。":"已填入本轮生成的文件。请核对器件与时序结果，确认后自动保存交付。"),
            Label("高云位流"),Choose(fs,"高云位流|*.fs"),Label("时序报告"),Choose(report,"时序报告|*.html;*.rpt;*.txt"),confirmed.Gap(0,18),
            Desc("墨玫只登记人工核对记录，不会向开发板写入数据。")),"关联",()=>Run(async()=>{
                await engine.Call("action",new{id=pid,op="attach_build",module=module.Key(),rev=revision,bitstream=fs.Text,timing=report.Text,confirmed=confirmed.IsChecked==true});
                Dismiss();await Refresh();Notice("已关联本模块构建。可在工程验收页核对其余条件。");
            }),650);
    }
    void Discuss(JsonNode data,string role="lead",string focus="")=>Run(async()=>{
        var key=data.S("id");var rev=data.I("rev");
        var history=await engine.Call("conversation",new{id=key});
        var choices=new[]{"lead","review"}.Concat(data.A("nodes").Select(n=>n.S("role"))).Distinct();
        var picker=Select(choices.Select(k=>(k,Role(k))),role).Wide(170);
        var question=Input("",3,Math.Max(500,1980-focus.Length));
        var feed=V();var scroller=Scroll(feed);scroller.MaxHeight=280;
        var status=Txt("",12.5,Muted,false,true);
        void Display(JsonNode result){
            feed.Children.Clear();
            foreach(var entry in result.A("messages").Reverse()){
                var answer=entry.S("answer");
                var body=V();
                var details=new Expander{Header=Txt(Brief(entry.S("question"),60),13.5,Ink,true,true),Content=body};
                details.Expanded+=(_,_)=>{
                    if(body.Children.Count==0)body.Put(entry.S("question").Length>60?Desc(entry.S("question")):null,
                        Row(null,Txt(Role(entry.S("role"))+"   ·   "+entry.When("time")+(entry.I("rev")!=rev?"  ·  旧版本":""),12,Wine),
                        Btn("复制答复",()=>{Clipboard.SetText(answer);Notice("已复制。");},"copy","bare")),Reading(answer,500));
                };
                feed.Put(details.Gap(0,6,0,6),Rule());if(feed.Children.Count==2)details.IsExpanded=true;
            }
            scroller.ScrollToTop();
        }
        Display(history);
        Button send=null;
        var stopBtn=Btn("停止",()=>Run(async()=>{await engine.Call("cancel_consult",new{id=key});}),"square","bare");
        stopBtn.Visibility=Visibility.Collapsed;
        send=Btn("发送问题",async()=>{
            if(string.IsNullOrWhiteSpace(question.Text)){Notice("请输入问题。");return;}
            bool Active()=>Sheet.Child!=null&&question.IsVisible;
            picker.IsEnabled=question.IsEnabled=send.IsEnabled=false;stopBtn.Visibility=Visibility.Visible;
            status.Text="正在只读分析，请稍候…";
            try{
                var result=await engine.Call("consult",new{id=key,rev,role=picker.Key(),question=(focus==""?"":"关于 "+focus+"，")+question.Text});
                if(pid==key&&result["token_usage"] is JsonNode usage&&usage.I("turns")>=project["token_usage"].I("turns")){
                    project["token_usage"]=usage.DeepClone();
                    if(!IsRunning)UpdateCompanions(project);
                }
                if(Active()){question.Clear();Display(result);status.Text="已回答，可以继续追问。";}
            }catch(Exception ex){if(Active())status.Text=ex.Message;}
            finally{picker.IsEnabled=question.IsEnabled=send.IsEnabled=true;stopBtn.Visibility=Visibility.Collapsed;}
        },"send","primary");
        var quick=Wrap();
        foreach(var s in new[]{"工程还有哪些问题？",data["quality"].A("checks").Count>0?"为什么不能烧录？":"怎么验证交付结果？","下一步需要补什么？"})
            quick.Put(Btn(s,()=>{question.Text=s;question.Focus();question.CaretIndex=s.Length;},"","rose").Gap(0,0,7,6));
        bool external=data["quality"].B("external");
        Dialog("询问工程师",V(Row(null,Txt(data.S("title")+(focus==""?"":"   /   "+focus),15,Ink,true),picker),
            Desc("发送后由本机 Codex 使用项目资料、问题和文件摘录回答，不改文件、不派工。"+(external?"对话仅在本次打开期间保留。":"本机保留最近 50 次问答。")),
            quick.Gap(0,7),question.Gap(0,4),
            Row(null,status,H(stopBtn,send)).Gap(0,9,0,9),Rule(),Row(null,Label("问答记录"),Btn("查看诊断",()=>Diagnostics(data),"shield-check","bare")),scroller),width:755);
    });
}
