using System.Windows.Controls.Primitives;

namespace Rosette;

public partial class Shell {
    string idea="",draftRoot="",team="auto";
    static ComboBox Mode(string key)=>Select([("auto","架构师组队"),("manual","手动组队")],key);
    string Kind(string k)=>meta["types"][k].S("name");
    string Family(string k)=>meta["platforms"].S(k);
    string[] roleIds=>meta.Keys("workers");
    string Roles(JsonNode n)=>string.Join("、",n.Keys("roles").Select(Role));
    Border homePage;
    FrameworkElement greeting;
    TextBox goalBox;
    readonly Dictionary<string,TextBlock> recentStatus=new();
    void UpdateRecentProjects(){
        foreach(var p in projects)
            if(recentStatus.TryGetValue(p.S("id"),out var label))label.Text=ProjectState(p);
    }
    // A fine line ornament for the home page. Keep the application mark monochrome.
    static FrameworkElement Petals(){
        var art=new Canvas{Width=186,Height=112,ClipToBounds=true,IsHitTestVisible=false};
        for(int j=0;j<20;j++){
            double t=j/19.0;
            var curve=new StreamGeometry();
            using(var pen=curve.Open()){
                for(int k=0;k<=440;k++){
                    double a=k*Math.PI/220;
                    double r=(10+36*t)*(1+.157*Math.Cos(5*a+6*t)+.035*Math.Sin(10*a+10*t));
                    var p=new Point(124+(r*Math.Cos(a-.28)),56+r*Math.Sin(a-.28));
                    if(k==0)pen.BeginFigure(p,false,true);else pen.LineTo(p,true,true);
                }
            }
            curve.Freeze();
            art.Put(new System.Windows.Shapes.Path{Data=curve,Stroke=C(Wine),StrokeThickness=.85,Opacity=.63-.31*t});
        }
        return art;
    }
    void FitHome(){
        if(page!="home"||homePage==null)return;
        double h=ActualHeight/uiScale;
        bool compact=h<691;
        homePage.Margin=new Thickness(34,compact?18:Math.Clamp((h-620)*.32,25,108),34,compact?14:34);
        greeting.Visibility=compact?Visibility.Collapsed:Visibility.Visible;
        goalBox.MinHeight=compact?66:104;
    }
    FrameworkElement Home(){
        var goal=Input(idea,4,8000);goal.BorderThickness=new Thickness(0);goal.FontSize=16;goal.Padding=new Thickness(4);
        var hint=Txt("描述你要做的产品、已有条件和希望交付的内容…",16,"Hint").Gap(6,5);
        hint.VerticalAlignment=VerticalAlignment.Top;hint.IsHitTestVisible=false;
        void Change(){idea=goal.Text;hint.Visibility=idea.Length==0?Visibility.Visible:Visibility.Hidden;}
        goal.TextChanged+=(_,_)=>Change();Change();
        var path=Txt("",13,Muted);
        string Dir()=>draftRoot==""?meta.S("root"):draftRoot;
        void SetDir(){path.Text=Dir()==""?"选择工作区":Path.GetFileName(Path.TrimEndingDirectorySeparator(Dir()));path.ToolTip=Dir();}
        SetDir();
        var folder=Tap(Row(Ui.Icon("folder-open",17,Muted).Gap(0,0,8),path),()=>{
            draftRoot=Folder(Dir())??Dir();SetDir();
        },pad:7);
        folder.HorizontalAlignment=HorizontalAlignment.Left;
        var mode=Mode(team).Wide(135);mode.SelectionChanged+=(_,_)=>team=mode.Key();
        var card=Box(V(GridOf(goal,hint),Rule().Gap(4,10,4,12),
            Row(null,folder,H(mode,Btn("配置项目",()=>Create(),"arrow-right","primary").Gap(10).Tall(36)))),Card,16,15,"Outline");
        var types=new UniformGrid{Columns=4};
        foreach(var (k,name,note) in new (string,string,string)[]{
            ("mcu","微控制器","MCU"),("fpga","可编程逻辑","FPGA"),("soc","处理器与主控","MPU / SoC"),("circuit","电路与 PCB","Electronics"),
            ("cad","机械结构","CAD"),("apps","软件开发","Software"),("robotics","机器人","Robotics"),("sim","仿真与验证","Simulation")}){
            var button=Tap(Row(Box(Ui.Icon(meta["types"][k].S("icon"),19,Wine),"IconPanel",8,9).Mid().Gap(0,0,11),
                V(Txt(name,14,Ink,true),Txt(note,12,Muted).Gap(0,3)).Mid()),()=>Create(k),Card,Line,12);
            types.Put(button.Gap(5,5,5,5).Tall(73));
        }
        recentStatus.Clear();
        var recent=V();
        if(projects.Count>0){
            recent.Put(Label("最近项目").Gap(0,27,0,7),Rule());
            foreach(var it in projects.Take(4)){
                var id=it.S("id");
                recentStatus[id]=Txt(ProjectState(it),12,Wine);
                recent.Put(Tap(Row(Ui.Icon("workflow",17,Muted).Gap(0,0,11),Txt(it.S("title"),14),H(recentStatus[id],Ui.Icon("chevron-right",15,Muted).Gap(13))),()=>Run(async()=>{page="flow";await Refresh(true,id);}),pad:11),Rule());
            }
        }
        goalBox=goal;
        greeting=Petals();
        var hero=V(Txt("想和团队一起做什么？",27,Ink,true),
            Txt("先描述产品目标，再确定模块与分工。方案由你确认后执行。",13.5,Muted,false,true).Gap(0,12)).Mid();
        var inner=V(Row(null,hero,greeting).Gap(0,8,0,21),card,
            Row(null,Txt("从工程类型开始",14,Ink,true),Btn("通用工程",()=>Create("general"),"plus","bare")).Gap(0,27,0,5),
            types.Gap(-5,0,-5),recent);
        inner.MaxWidth=800;
        homePage=Box(inner,"Transparent");FitHome();return Scroll(homePage);
    }
    (FrameworkElement widget,Func<object[]> read) Modules(string preset=null,JsonNode source=null,Action<bool> targets=null){
        var host=V();
        var fields=new List<Func<object>>();
        var families=new List<Func<string>>();
        void UpdateTargets()=>targets?.Invoke(families.Any(f=>f()=="gowin"));
        void Add(string kind,string family,string value,string routeText="",string toolText="",string savedTarget=""){
            if(fields.Count>=12){Notice("一个产品最多包含 12 个模块。");return;}
            var cat=Select(meta.Keys("type_order").Select(k=>(k,Kind(k))),kind).Wide(184);
            var model=Input(value,1,120);
            var familyHost=new ContentControl{HorizontalContentAlignment=HorizontalAlignment.Stretch,VerticalContentAlignment=VerticalAlignment.Center}.Wide(183).Gap(8,0,8);
            var route=Input(routeText,1,100);
            var tool=Input(toolText,1,100);
            var hint=Txt("",12,Muted,false,true);
            var picker=new ContentControl{HorizontalContentAlignment=HorizontalAlignment.Stretch}.Wide(100);
            ComboBox series=null,goalType=null;
            var goalHost=new ContentControl{HorizontalContentAlignment=HorizontalAlignment.Stretch}.Wide(215);
            var goalHint=Txt("",12,Muted,false,true);
            void OfferGoals(string wanted){
                var options=meta["target_options"].Keys(series.Key());
                goalType=Select(options.Select(k=>(k,meta["targets"].S(k))),wanted);
                goalType.Tag="module-target";goalHost.Content=goalType;
                void Explain()=>goalHint.Text=goalType.Key() switch{
                    "flash"=>"核对器件、引脚、时钟、时序和 .fs 文件",
                    "native"=>"核对工程、引脚和时钟约束",
                    "source"=>"仅验收源码及所选文档",
                    "firmware"=>"要求链接成功及有效 HEX 或 BIN",
                    "software"=>"需运行用例或关联测试与启动记录",
                    "fpga"=>"需要板级约束、时序报告及位流",
                    "pcb"=>"核对电气设计与生产资料",
                    "simulation"=>"保留输入、测量条件和仿真结果",
                    "cad"=>"核对模型及几何回读结果",
                    _=>"需核对目标身份及健康检查"};
                goalType.SelectionChanged+=(_,_)=>Explain();Explain();
            }
            var chooseTool=Btn("",()=>{
                var menu=new ContextMenu{PlacementTarget=tool,Placement=PlacementMode.Bottom,MaxHeight=300};
                foreach(var app in meta.Map("tools").Select(kv=>kv.Value)
                    .Where(t=>t.S("path")!=""&&t.Keys("matches").Contains(series.Key())).OrderBy(t=>t.S("name"))){
                    var item=new MenuItem{Header=app.S("name"),ToolTip=app.S("path")};
                    item.Click+=(_,_)=>tool.Text=app.S("name");
                    menu.Items.Add(item);
                }
                if(menu.Items.Count==0){Notice("未找到匹配的本机软件，可直接填名称或前往「软件支持」扫描。");return;}
                menu.IsOpen=true;
            },"chevron-down","bare").Hint("选择已检测到的兼容软件");
            void CheckTool(){
                if(series==null)return;
                var name=tool.Text.Trim();
                if(name==""&&series.Key()=="gowin")name="GOWIN";
                hint.Visibility=name==""?Visibility.Collapsed:Visibility.Visible;
                static string Normalize(string s)=>System.Text.RegularExpressions.Regex.Replace(s,@"[\s._-]","").ToLowerInvariant();
                var app=meta.Map("tools").Select(v=>v.Value).Where(t=>t.Keys("matches").Contains(series.Key())&&
                    t.Keys("aliases").Append(t.S("name")).Any(a=>Normalize(a)==Normalize(name))).OrderByDescending(t=>t.S("path")!="").FirstOrDefault();
                bool found=app.S("path")!="";
                var profile=app==null?null:meta["profiles"][app.S("id")];
                hint.Text=found?profile.S("status")+"    ·    "+profile.S("title")+"。"+(profile.S("status")=="需配置"?"请前往软件支持检查组件。":"") :
                    "未匹配到 "+name+"。可在软件支持中绑定，或先交付源码和导入步骤。";
                hint.Foreground=C(found?Green:Wine);
            }
            tool.TextChanged+=(_,_)=>CheckTool();
            void Fill(string first){
                var t=meta["types"][cat.Key()];
                series=Select(t.Keys("order").Select(k=>(k,t["options"].S(k))),first);
                familyHost.Content=series.Hint(t.S("label"));model.ToolTip=t.S("hint");
                var routes=meta["routes"].Keys(cat.Key());
                var pick=Select(new[]{("","选路线")}.Concat(routes.Select(r=>(r,r))));
                pick.SelectionChanged+=(_,_)=>{if(pick.Key()!=""){route.Text=pick.Key();pick.SelectedIndex=0;}};
                picker.Content=pick;pick.IsEnabled=routes.Length>0;
                foreach(ComboBoxItem option in pick.Items)option.ToolTip=option.Content;
                series.SelectionChanged+=(_,_)=>{CheckTool();OfferGoals("");UpdateTargets();};CheckTool();OfferGoals(first==family?savedTarget:"");UpdateTargets();
            }
            Fill(family);
            cat.SelectionChanged+=(_,_)=>{route.Text=tool.Text=model.Text="";Fill("");};
            Func<object> get=()=>new{kind=cat.Key(),family=series.Key(),model=model.Text,route=route.Text,tool=tool.Text,target=goalType.Key()};
            fields.Add(get);families.Add(()=>series.Key());UpdateTargets();
            StackPanel row=null;
            row=V(Row(H(cat,familyHost),model,Btn("",()=>{
                if(fields.Count==1){Notice("至少保留一个模块。");return;}
                families.RemoveAt(fields.IndexOf(get));fields.Remove(get);host.Children.Remove(row);UpdateTargets();
            },"x","bare").Gap(6).Hint("移除模块")),
                Row(H(picker,route.Wide(203).Gap(8).Hint("可手填技术路线，留空时由架构师评估或追问"),Txt("开发工具",12,Muted).Gap(14,0,9)),
                    tool.Hint("选填名称或常用简称，也可从右侧选择已检测到的软件"),chooseTool).Gap(0,7,37),hint.Gap(0,6),
                Row(H(Txt("交付目标",13,Muted).Wide(78),goalHost),goalHint.Gap(12)).Gap(0,9,37),Rule().Gap(0,10,0,9));
            host.Put(row);
        }
        if(preset!=null)Add(preset,"","");
        else foreach(var m in (source??meta).A("modules"))Add(m.S("kind"),m.S("family"),m.S("model"),m.S("route"),m.S("tool"),m.S("target")!=""?m.S("target"):source.S("target"));
        if(fields.Count==0)Add("general","other","");
        var widget=V(Row(null,Label("产品模块"),Btn("添加模块",()=>Add("apps","",""),"plus","bare")).Gap(0,8),
            Desc("路线可选择或手填。工具可选本机软件或手填名称。留空时由架构师评估，关键条件不清时会先追问。"),
            H(Txt("工程类型",12,Muted).Wide(192),Txt("系列或方向",12,Muted).Wide(191),Txt("型号或模块名称（可选）",12,Muted)).Gap(0,2,0,6),host);
        return(widget,()=>fields.Select(f=>f()).ToArray());
    }
    (FrameworkElement widget,TextBox field) RootPicker(string current){
        var dir=Input(current,1,480,true);
        return (Row(null,dir,Btn("选择文件夹",()=>dir.Text=Folder(dir.Text)??dir.Text,"folder-open").Gap(8)),dir);
    }
    void Create(string preset=null,JsonNode source=null){
        var title=Input(source.S("title"),1,52);
        var goal=Input(source==null?idea:source.S("goal"),3,8000);
        var dir=RootPicker(source!=null?source.S("workspace"):draftRoot==""?meta.S("root"):draftRoot);
        var budget=Input(source.I("token_budget")==0?"":source.S("token_budget"),1,9);
        budget.Tag="token-budget";
        var mod=Modules(preset,source);
        var models=ModelFields(source);
        var documents=DocumentKeys(source);
        var mode=Mode(source==null?team:source.S("mode")).Wide(150);
        var limit=Select(Enumerable.Range(1,8).Select(i=>(i.ToString(),i+" 项")),source==null?"2":source.S("limit")).Wide(86);
        var auto=Check("派工前自动安装所选技能",source==null||source.B("skill_auto"));
        var choices=roleIds.ToDictionary(r=>r,r=>Check(Role(r),source.S("mode")=="manual"&&source.Keys("roles").Contains(r)).Wide(156));
        var count=Txt("",12,Wine,true);
        void CountRoles()=>count.Text=$"已选 {choices.Values.Count(x=>x.IsChecked==true)} / {choices.Count}";
        foreach(var item in choices.Values){item.Checked+=(_,_)=>CountRoles();item.Unchecked+=(_,_)=>CountRoles();}
        CountRoles();
        void ChooseAll(bool value){foreach(var item in choices.Values)item.IsChecked=value;}
        var workers=V(Row(null,Desc("架构师和独立审查员另计，按依赖和并行上限执行。"),
            H(count,Btn("全选岗位",()=>ChooseAll(true),"","bare"),Btn("清空选择",()=>ChooseAll(false),"","bare"))),
            Wrap(choices.Values.ToArray()));
        void ToggleTeam()=>workers.Visibility=mode.Key()=="auto"?Visibility.Collapsed:Visibility.Visible;
        mode.SelectionChanged+=(_,_)=>ToggleTeam();ToggleTeam();
        var docs=V();
        var refs=new List<Func<object>>();
        var extra=Input(source.S("materials"),3,16000);
        void AddReference(JsonNode r){
            var scope=Select(new[]{("all","全部岗位")}.Concat(roleIds.Select(k=>(k,Role(k)))),r.S("role")).Wide(163);
            var preview=Input(r.S("body"),4,20000);
            Func<object> item=()=>new{role=scope.Key(),name=r.S("name"),body=preview.Text};
            var panel=V();refs.Add(item);
            panel.Put(Row(null,Txt(r.S("name"),13),H(scope,Btn("",()=>{refs.Remove(item);docs.Children.Remove(panel);},"x","bare"))),preview.Gap(0,6,0,8));
            docs.Put(panel);
        }
        foreach(var r in source.A("references"))AddReference(r);
        void Attach(){
            if(refs.Count>=6){Notice("最多添加 6 份参考资料。");return;}
            if(dir.field.Text==""){Notice("先选择产品工作区。");return;}
            var native=Open(dir:dir.field.Text);if(native==null)return;
            Run(async()=>{
                var r=await engine.Call("inspect",new{root=dir.field.Text,native});
                AddReference(r);
            });
        }
        dir.field.TextChanged+=(_,_)=>{docs.Children.Clear();refs.Clear();};
        var body=V(Label("项目名称（留空时从目标提取）"),title,Label("项目目标与交付要求"),goal,
            Label("产品工作区"),dir.widget,DocumentSelector(source,documents),models.Widget.Gap(0,10),Rule().Gap(0,10),mod.widget,
            Rule().Gap(0,6,0,14),
            H(mode,Txt("并行上限",13,Muted).Gap(24,0,9),limit,auto.Gap(24)),workers,
            Row(H(Txt("Token 预算",13,Muted).Wide(90),budget.Wide(125)),Txt("留空不限。收到用量达到预算后暂停新任务，已启动的请求可能超出。",13,Muted,false,true).Gap(14)).Gap(0,11),
            Rule().Gap(0,14,0,12),
            new Expander{IsExpanded=refs.Count>0,Header=Txt("补充约束与参考文件",13,Ink,true),Content=V(extra.Gap(0,10),Row(null,Desc("所选资料会发给架构师、审查员和指定岗位。"),Btn("添加工作区文件",Attach,"file-plus-2")),docs)});
        Dialog(source==null?"新建项目":"复制项目配置",body,"开始规划",()=>{
            if(string.IsNullOrWhiteSpace(goal.Text)){Notice("请填写项目目标。");goal.Focus();return;}
            if(dir.field.Text.Length==0){Notice("请手动选择产品工作区。");return;}
            if(!models.Valid())return;
            if(!int.TryParse(budget.Text.Trim()==""?"0":budget.Text,out int tokenBudget)||tokenBudget<0||tokenBudget>100000000){
                Notice("预算请输入 0 到 100000000 的整数。");return;
            }
            var roles=choices.Where(kv=>kv.Value.IsChecked==true).Select(kv=>kv.Key).ToArray();
            if(mode.Key()=="manual"&&(roles.Length<1||roles.Length>roleIds.Length)){Notice($"请指定 1 至 {roleIds.Length} 个岗位。");return;}
            Run(async()=>{
                var r=await engine.Call("create",new{title=title.Text,goal=goal.Text,target="auto",token_budget=tokenBudget,workspace=dir.field.Text,modules=mod.read(),documents,source=source.S("id"),mode=mode.Key(),roles,
                    codex_model=models.Main.Value,role_models=models.Overrides(),effort=models.Main.Effort,role_efforts=models.Efforts(),
                    limit=int.Parse(limit.Key()),rules=source?["rules"]??meta["rules"],materials=extra.Text,references=refs.Select(x=>x()).ToArray(),skill_auto=auto.IsChecked==true});
                idea="";draftRoot=dir.field.Text;team=mode.Key();Dismiss();page="flow";await Refresh(true,r.S("id"));
            });
        },755,"arrow-right");
    }
    FrameworkElement Space(){
        var dir=RootPicker(meta.S("root"));
        var bind=Check("同时更新当前项目的工作区（保留原文件）");
        var mod=Modules();
        var body=V(PageHead("产品工作区","一个产品共用一个文件夹，各专业的交付按模块存放。"),
            Box(V(Label("默认文件夹"),dir.widget,mod.widget,project==null?null:bind.Gap(0,15),
            Row(null,Desc("模块设置用于新项目，已有项目保留原分工。"),Btn("保存设置",()=>Run(async()=>{
                meta=await engine.Call("workspace",new{root=dir.field.Text,modules=mod.read(),bind=bind.IsChecked==true?pid:""});
                draftRoot=meta.S("root");await Refresh();Notice("工作区设置已保存。");
            }),"check","primary")).Gap(0,13)),Card,19,11,Line),
            Label("当前使用的目录").Gap(0,24),Desc(workspace==""?"尚未选择工作区":workspace),
            Wrap(Btn("打开文件夹",()=>Reveal(),"folder-open").Gap(0,5,8),Btn("预览工程文件",Inspect,"file-text").Gap(0,5)));
        return body;
    }
    void Reveal(string target=null)=>Run(async()=>{await engine.Call("reveal",new{root=workspace,target});});
    void Inspect(){
        if(workspace==""){Notice("请先设置工作区。");return;}
        var native=Open(dir:workspace);if(native==null)return;
        Run(async()=>{
            var r=await engine.Call("inspect",new{root=workspace,native,reading=true});
            if(IsMarkdown(native)){PreviewText("文档预览",r.S("name"),r.S("body"));return;}
            var list=Wrap();
            foreach(var k in r.Keys("matches"))list.Put(Btn("用 "+meta["tools"][k].S("name")+" 打开",()=>Launch(k,native),"arrow-up-right").Gap(0,8,8));
            Dialog("文件预览",V(Desc(r.S("name")),Input(r.S("body"),14,100000,true),list),width:755);
        });
    }
    FrameworkElement People(){
        var p=V(PageHead("专业团队","架构师负责分工，专业岗位独立交付，审查员核对结果。岗位要求应用于新项目。"));
        foreach(var (id,role) in meta.Map("roles")){
            var rule=meta["rules"].S(id);
            p.Put(ListItem(RoleIcon(id),Role(id),role[2].S()+(rule.Length==0?"":"\n补充要求  ·  "+rule),Btn("岗位要求",()=>{
                var note=Input(rule,5,1600);
                Dialog(Role(id),V(Desc(role[2].S()),Label("补充要求"),note),"保存",()=>Run(async()=>{
                    var rules=meta["rules"].DeepClone();if(note.Text.Trim()=="")rules.AsObject().Remove(id);else rules[id]=note.Text.Trim();
                    await engine.Call("rules",rules);meta=await engine.Call("info");Dismiss();Render();
                }));
            },"pencil")));
        }
        return p;
    }
}
