using Polygon=System.Windows.Shapes.Polygon;
using PathShape=System.Windows.Shapes.Path;

namespace Rosette;

public partial class Shell {
    Canvas graph,world;
    double zoom=1,worldWidth,worldHeight;
    Vector pan;
    bool asList,hideDetails;
    bool overviewGraph;
    TextBlock overall,tokenLabel;
    Border progressFill;
    TextBlock percentage,progressText,eventTime,eventMessage;
    ScrollViewer inspector;
    StackPanel recentEvents;
    string detailId;
    ContentControl flowHead;
    readonly Dictionary<string,Action<string,bool>> paintNodes=new();
    readonly List<Action<string>> paintEdges=new();
    string ColorOf(string state)=>state switch{"done" or "passed"=>Green,"returned" or "rejected"=>"Danger","active" or "fixing" or "fixqueued"=>Wine,"failed"=>"Danger",_=>Muted};
    void ZoomBy(double factor){zoom=Math.Clamp(zoom*factor,.5,nodes.Count>8?6:2.4);PlaceGraph();}
    string VisualState(JsonNode node){
        string raw=node.S("state"),id=node.S("id");
        if(node.A("review_notes").Count>0&&project["repair"]!=null&&raw is "pending" or "active")
            return raw=="active"?"fixing":"fixqueued";
        if(raw!="done")return raw;
        if(id=="plan")return project.S("status")=="approval"?"planned":"approved";
        if(id=="review")return node["result"].B("passed")?project["quality"].B("can_accept")?"passed":"blocked":"rejected";
        return project["quality"].A("issues").Any(i=>i.S("task")==id)?"returned":"submitted";
    }
    static string DisplayStage(JsonNode p){
        if(p.S("status")=="paused"&&p.B("budget_hold"))return "budget";
        if(p.S("status") is "ready" or "changes" && p["hold"].S("kind")!="")return p["hold"].S("kind");
        if(p.S("status")=="ready"&&!p["quality"].B("can_accept"))return "blocked";
        return p.S("status")=="working"&&p.S("stage")!=""?p.S("stage"):p.S("status");
    }
    string ProgressText(){
        var st=DisplayStage(project);var round=project["repair"].I("round");
        if(project.S("interface_help")!="")return "接口多次往返，等待补充条件";
        if(project.B("budget_hold"))return "Token 预算已用完，可在工程验收页调整";
        if(st=="approval")return $"请核对 {workers.Count()} 项任务的分工和验收要求";
        if(st=="clarifying")return $"架构师有 {project.A("questions").Count} 个问题等你答复";
        if(st=="ready"&&round==0)return "本轮交付检查通过，等待你验收";
        if(st=="done")return "已验收，可查看或导出交付文件";
        if(project.S("status")=="working"){
            var ask=project.A("requests").LastOrDefault(q=>q["answered"]==null);
            if(ask!=null)return ask.S("from_task")+" 正在等待 "+ask.S("to")+" 交接 "+Brief(ask.S("path"),30);
            var label=st switch{
                "assigning"=>"架构师正在分配功能优化",
                "optimizing"=>"工程师正在优化功能，完成后自动复审",
                "repairing"=>"工程师正在修复，完成后自动复审",
                "rechecking"=>"正在核对修复结果与整套工程",
                "coordinating"=>"正在调整跨模块修复方案",
                "checking"=>"正在核对工程接口与交付目标",
                "simulating"=>"正在运行工程仿真",
                "building"=>"正在生成高云位流与时序报告",_=>""};
            if(label!="")return (round>0?$"第 {round} 轮   ·   ":"")+label;
        }
        if(project.B("adopted")&&st=="approval")return "已保留原工程，确认派工后自动修复并复审";
        if(project["hold"].S("message")!="")return Brief(project["hold"].S("message"),42);
        if(st=="ready"&&round>0)return $"已自动修复 {round} 轮   ·   交付检查通过";
        if(st=="changes")return "可继续自动修复，已完成的模块会保留";
        if(project.S("status") is "ready" or "changes" or "done")return project["quality"].S("summary");
        return workers.Count(n=>n.S("state")=="done")+" / "+workers.Count()+" 个专业任务已提交   ·   最多 "+project.I("limit")+" 项并行";
    }
    JsonNode FocusNode()=>nodes.FirstOrDefault(n=>n.S("id")==selected)??nodes.FirstOrDefault(n=>n.S("state") is "active" or "failed")??
        (project.S("status") is "ready" or "changes" or "done"?nodes.Last():workers.FirstOrDefault(n=>n.S("state")=="pending")??workers.FirstOrDefault())??nodes.First();
    FrameworkElement FlowTitle(){
        var st=project.S("status");
        var actions=H();
        void Add(string name,Action fn,string key,string style="normal")=>actions.Put(Btn(name,fn,key,style).Gap(7));
        if(project["undo_remove"]!=null)Add("撤销删除",()=>Act("undo_remove"),"undo-2");
        if(st=="clarifying")Add("答复架构师",Clarify,"send","primary");
        else if(st=="approval"){
            Add("重新规划",()=>ReturnTask(true),"refresh-cw");Add("核对方案",Approve,"check","primary");
        }else if(st is "planning" or "working")Add("暂停",()=>Act("stop"),"square");
        else if(st is "paused" or "failed")Add(project.S("interface_help")==""?"继续执行":"补充接口",ResumeTeam,"play","primary");
        else if(st is "ready" or "changes"){
            if(st=="ready"&&project["quality"].B("can_accept")){
                Add("优化功能",Improve,"pencil");
                Add("确认验收",()=>Ask("验收本轮成果？","请确认必要的构建与实机验证已经完成，验收后将锁定分工。","确认验收",()=>Act("accept")),"check-check","primary");
            }else{
                if(project["hold"].S("kind")=="build")Add("核对构建",AttachBuild,"folder-open",project["build_candidate"]==null?"normal":"primary");
                Add(project["hold"].S("kind")=="input"?"补充资料":project["hold"].S("kind")=="build"?"重试构建":"继续修复",ContinueRepair,"play",project["build_candidate"]==null?"primary":"normal");
            }
        }else if(st=="done")Add("导出成果",Export,"download","primary");
        bool blocked=st=="ready"&&!project["quality"].B("can_accept");
        if(project["hold"].S("kind")=="evidence"||project.B("budget_hold"))Add("工程验收",()=>Go("acceptance"),"shield-check","rose");
        else Add("交付检查",()=>Diagnostics(project),"shield-check");
        if(!IsRunning)Add("",()=>TrashDialog(project),"trash-2","bare");
        var title=V(Row(Ui.Tag(State(DisplayStage(project)),!blocked&&st is ("done" or "ready")).Gap(0,0,11),Txt(project.S("title"),19,Ink,true).Hint(project.S("title")),actions),
            Row(null,progressText=Txt(ProgressText(),14,blocked||st=="changes"?Wine:Muted,true,true),
            H(!project.B("collaboration")?null:Btn("工程交接",Handoffs,"layers-3","bare"),project.S("build_input")==""?null:Btn("工程目录",()=>Reveal(project.S("build_input")),"folder-open","bare"),Btn("项目要求",Overview,"clipboard-list","bare"),Btn(asList?"画布":"列表",()=>{asList=!asList;Render();},asList?"workflow":"list","bare"),
              Btn("",()=>{hideDetails=!hideDetails;Render();},hideDetails?"panel-right-open":"panel-right-close","bare").Hint("切换任务详情"))).Gap(0,7));

        var fill=progressFill=Box(null,Wine,0,3).Tall(6).Wide(0);
        fill.HorizontalAlignment=HorizontalAlignment.Left;
        var meter=Box(fill,Line,0,3).Wide(100).Tall(6).Mid();
        overall=Txt("",13,Ink,true).Hint(DeskState.Formula);
        tokenLabel=Txt("",13,Muted);
        title.Put(Row(meter.Gap(1,0,12),overall,tokenLabel).Gap(0,7,5,0));
        return title.Gap(21,14,16,13);
    }
    FrameworkElement Flow(){
        paintNodes.Clear();paintEdges.Clear();detailId=null;recentEvents=null;
        flowHead=new ContentControl{Content=FlowTitle(),HorizontalContentAlignment=HorizontalAlignment.Stretch};
        if(selected!=""&&!nodes.Any(x=>x.S("id")==selected))selected="";
        inspector=hideDetails?null:Scroll(null);
        var detail=hideDetails?null:Box(inspector,Card,16,0).Wide(280);
        UIElement area;
        if(asList){
            var list=V();
            foreach(var n in nodes){
                string key=n.S("id"),role=n.S("role");
                var state=Txt("",13,Muted,true);
                var wait=Txt("",13,Muted,false,true);
                var entry=Tap(Row(Ui.Icon(RoleIcon(role),19,Wine).Gap(2,0,14),
                    V(Txt((n.A("paths").Count>0?key+"    ":"")+n.S("title"),15,Ink,true,true),wait.Gap(0,5)),state.Gap(10)),()=>SelectNode(key),pad:14);
                paintNodes[key]=(value,pick)=>{
                    state.Text=State(value);
                    var task=nodes.First(u=>u.S("id")==key);
                    var deps=nodes.Where(t=>task.Keys("depends").Contains(t.S("id"))&&t.S("id")!="plan").ToList();
                    var pending=Join(deps.Where(t=>t.S("state")!="done").Select(t=>t.S("id")));
                    wait.Text=Role(role)+(pending!=""?"   ·   等待 "+pending:deps.Count>0?"   ·   前置 "+Join(deps.Select(t=>t.S("id"))):task.A("paths").Count>0?"   ·   可独立工作":"");
                    state.Foreground=C(ColorOf(value));
                    entry.Background=C(pick?Pale:Card);
                };
                list.Put(entry,Rule());
            }
            area=Scroll(list.Gap(10,4,10,6));
        }else{
            var tile=new DrawingBrush(new GeometryDrawing(C("Dot"),null,new EllipseGeometry(new Point(1,1),.9,.9))){
                ViewportUnits=BrushMappingMode.Absolute,Viewport=new Rect(0,0,20,20),ViewboxUnits=BrushMappingMode.Absolute,Viewbox=new Rect(0,0,20,20),TileMode=TileMode.Tile};
            var viewport=graph=new Canvas{Background=tile,ClipToBounds=true};
            viewport.SizeChanged+=(_,_)=>{if(viewport==graph)PlaceGraph();};
            viewport.MouseWheel+=(_,e)=>{ZoomBy(e.Delta>0?1.12:1/1.12);e.Handled=true;};
            Point anchor=default;Vector was=default;
            viewport.MouseLeftButtonDown+=(_,e)=>{
                if(e.OriginalSource!=viewport)return;
                anchor=e.GetPosition(viewport);was=pan;viewport.CaptureMouse();viewport.Cursor=Cursors.SizeAll;
            };
            viewport.MouseMove+=(_,e)=>{
                if(!viewport.IsMouseCaptured)return;
                pan=was+(e.GetPosition(viewport)-anchor);PlaceGraph();
            };
            viewport.MouseLeftButtonUp+=(_,_)=>viewport.ReleaseMouseCapture();
            viewport.LostMouseCapture+=(_,_)=>viewport.Cursor=null;
            percentage=Txt("100%",12,Muted).Wide(42);percentage.TextAlignment=TextAlignment.Center;
            var bar=Box(H(Btn("",()=>ZoomBy(.85),"minus","bare").Hint("缩小"),percentage,Btn("",()=>ZoomBy(1/.85),"plus","bare").Hint("放大"),
                Btn("全图",()=>{overviewGraph=true;zoom=1;pan=new Vector();PlaceGraph();},"maximize","bare"),
                Btn("还原",()=>{overviewGraph=false;zoom=1;pan=new Vector();PlaceGraph();},"","bare").Hint("按易读字号显示")),Card,2,8,Line).Gap(14,0,0,14);
            bar.HorizontalAlignment=HorizontalAlignment.Left;bar.VerticalAlignment=VerticalAlignment.Bottom;
            area=GridOf(Box(viewport,"Canvas"),bar);
            BuildGraph();
        }
        eventTime=Txt("",12,Muted).Gap(9,0,14);eventMessage=Txt("",13);
        var footer=Row(H(Ui.Icon("history",15,Muted),eventTime),eventMessage,Btn("运行记录",()=>Go("log"),"chevron-right","bare"));
        UpdateFlow(null);
        return Col(V(flowHead,Rule()),Row(null,area,detail),V(Rule(),footer.Gap(20,7,12,7)));
    }
    void SelectNode(string key){
        selected=key;
        if(hideDetails){hideDetails=false;Render();}
        else UpdateFlow(project);
    }
    // Dispatch and log notifications normally only change a few properties.
    // A new plan or a different set of edges is the only reason to rebuild the graph.
    bool SamePlan(JsonNode before){
        var old=before.A("nodes");
        return old.Count==nodes.Count&&old.Zip(nodes).All(pair=>{
            var (a,b)=pair;
            return a.S("id")==b.S("id")&&a.S("role")==b.S("role")&&a.S("title")==b.S("title")&&
                    a.S("brief")==b.S("brief")&&a.Keys("paths").SequenceEqual(b.Keys("paths"))&&a.Keys("depends").SequenceEqual(b.Keys("depends"));
        });
    }
    void UpdateFlow(JsonNode before){
        if(before!=null&&DisplayStage(before)!=DisplayStage(project))flowHead.Content=FlowTitle();
        progressText.Text=ProgressText();
        progressText.ToolTip=progressText.Text;
        var desk=CaptureDesk(project);
        progressFill.Width=Math.Max(0,desk.Percent);
        overall.Text=desk.Ratio+"    "+desk.Count;
        tokenLabel.Text=desk.Tokens=="暂无统计"?"":"Token   "+desk.Tokens;
        tokenLabel.ToolTip=desk.Breakdown;
        var last=project.A("events").FirstOrDefault();
        eventTime.Text=last.When("time");eventMessage.Text=last.S("msg");eventMessage.ToolTip=last.S("msg");
        var chosen=FocusNode();
        var focus=chosen.S("id");
        var prior=before.A("nodes").FirstOrDefault(n=>n.S("id")==focus);
        foreach(var n in nodes){
            var key=n.S("id");
            var old=before.A("nodes").FirstOrDefault(u=>u.S("id")==key);
            if(asList||before.S("status")!=project.S("status")||old==null||old.S("state")!=n.S("state")||focus!=detailId&&(key==focus||key==detailId))
                paintNodes[key](VisualState(n),key==focus);
        }
        if(detailId!=focus)foreach(var paint in paintEdges)paint(focus);
        if(inspector!=null){
            if(detailId!=focus||before.S("status")!=project.S("status")||!JsonNode.DeepEquals(prior,chosen)){
                var offset=focus==detailId?inspector.VerticalOffset:0;
                recentEvents=null;inspector.Content=Detail(chosen);inspector.ScrollToVerticalOffset(offset);
            }else if(recentEvents!=null&&!ReferenceEquals(project,before)){
                UpdateRecent(focus);
            }
        }
        detailId=focus;
    }
    void UpdateRecent(string key){
        var rows=project.A("events").Where(e=>e.S("task")==key).Take(4).ToList();
        var cells=recentEvents.Children.OfType<TextBlock>().ToArray();
        for(int i=0;i<4;i++){
            var row=rows.ElementAtOrDefault(i);
            cells[2*i].Text=row.When("time");
            cells[2*i+1].Text=row.S("msg");
            cells[2*i].Visibility=cells[2*i+1].Visibility=row==null?Visibility.Collapsed:Visibility.Visible;
        }
    }
    // Transform a retained drawing. Do not rebuild controls on mouse moves.
    void PlaceGraph(){
        var c=graph;
        if(c==null||c.ActualWidth<30||c.ActualHeight<30||world==null)return;
        double fit=overviewGraph?Math.Clamp(Math.Min((c.ActualWidth-38)/worldWidth,(c.ActualHeight-78)/worldHeight),.12,1):1;
        var z=Math.Round(fit*zoom,3);
        percentage.Text=Math.Round(z*100)+"%";
        var dpi=VisualTreeHelper.GetDpi(c);
        double SnapTo(double x,double ratio)=>Math.Round(x*ratio*uiScale)/(ratio*uiScale);
        var x=SnapTo((c.ActualWidth-worldWidth*z)/2+pan.X,dpi.DpiScaleX);
        var y=SnapTo((c.ActualHeight-35-worldHeight*z)/2+pan.Y,dpi.DpiScaleY);
        ((MatrixTransform)world.RenderTransform).Matrix=new Matrix(z,0,0,z,x,y);
    }
    void BuildGraph(){
        var ranks=new Dictionary<string,int>();
        foreach(var n in nodes)ranks[n.S("id")]=n.Keys("depends").Select(a=>ranks.GetValueOrDefault(a)+1).DefaultIfEmpty(0).Max();
        var layers=nodes.GroupBy(n=>ranks[n.S("id")]).Select(g=>g.ToArray()).ToArray();
        const double w=208,h=72,sx=232,sy=102;
        world=new Canvas{RenderTransform=new MatrixTransform()};
        worldWidth=(layers.Max(g=>g.Length)-1)*sx+w;worldHeight=(layers.Length-1)*sy+h;
        graph.Put(world);
        var pos=new Dictionary<string,Point>();
        for(int l=0;l<layers.Length;l++){
            var layer=layers[l];for(int j=0;j<layer.Length;j++)pos[layer[j].S("id")]=new Point(worldWidth/2+(j-(layer.Length-1)/2.0)*sx,l*sy);
        }
        foreach(var n in nodes){
            var child=n.S("id");Point dst=pos[child];
            foreach(var parent in n.Keys("depends")){
                Point src=pos[parent]+new Vector(0,h);
                var mid=(src.Y+dst.Y)/2;
                var curve=new PathFigure{StartPoint=src};
                curve.Segments.Add(new BezierSegment(new Point(src.X,mid),new Point(dst.X,mid),dst,true));
                var edge=new PathShape{Data=new PathGeometry([curve]),StrokeThickness=1.7,IsHitTestVisible=false};
                var arrow=new Polygon{Points=[new Point(dst.X-4,dst.Y-7),new Point(dst.X+4,dst.Y-7),dst],IsHitTestVisible=false};
                world.Put(edge,arrow);
                paintEdges.Add(focus=>edge.Stroke=arrow.Fill=C(focus==child||focus==parent?"LinkFocus":"Connector"));
            }
        }
        foreach(var n in nodes){
            var key=n.S("id");var p=pos[key];var r=n.S("role");
            var state=Txt("",13,Muted,true);
            var node=Tap(V(Row(Ui.Icon(RoleIcon(r),15,Wine).Gap(0,0,7),Txt(Role(r),13,Muted),state),
                Txt(n.S("title"),15,Ink,true).Gap(0,6)),()=>SelectNode(key),Card,"Outline",11).Wide(w).Tall(h).Hint(n.S("brief"));
            paintNodes[key]=(st,pick)=>{
                state.Text=State(st);state.Foreground=C(ColorOf(st));
                node.Background=C(pick?"NodeFocus":Card);node.BorderBrush=C(st is "returned" or "rejected"?"Danger":pick?Wine:"Outline");
            };
            Canvas.SetLeft(node,p.X-w/2);Canvas.SetTop(node,p.Y);world.Put(node);
        }
    }
    FrameworkElement Detail(JsonNode n){
        string st=VisualState(n),key=n.S("id");
        var result=n["result"];
        var p=V(Row(null,Txt("任务详情",12.5,Muted),Ui.Tag(State(st),st=="passed")),Txt(n.S("title"),17,Ink,true,true).Gap(0,13,0,8),
            H(Ui.Icon(RoleIcon(n.S("role")),17,Wine),Txt(Role(n.S("role")),13,Wine,true).Gap(7)));
        var issues=project["quality"].A("issues").Where(i=>key=="review"||i.S("task")==key).ToList();
        if(issues.Count>0&&selected!=""){
            p.Put(Btn($"查看 {issues.Count} 项问题",()=>Diagnostics(project,key),"shield-check","rose").Gap(0,12));
            if(st=="returned")p.Put(Btn("退回此任务",()=>ReturnTask(false,key),"undo-2").Gap(0,7));
        }
        p.Put(Btn("询问"+Role(n.S("role")),()=>Discuss(project,n.S("role"),key),"send","bare").Gap(0,5));
        var next=NextModel(n.S("role"))+" · "+NextEffort(n.S("role"));
        var last=ModelName(n.S("requested_model"))+(n["requested_effort"]==null?"":" · "+EffortName(n.S("requested_effort")));
        if(st!="pending")p.Put(Txt("请求模型    "+last,12,Muted,false,true).Gap(0,8));
        if(st=="pending"||st is "failed" or "clarifying"&&next!=last)
            p.Put(Txt("下次模型    "+next,12,Muted,false,true).Gap(0,8));
        p.Put(Rule().Gap(0,14,0,3));
        void Add(string name,string value){if(value!="")p.Put(Label(name),Fold(value,66));}
        if(key=="plan"&&project.S("status")=="clarifying"){
            p.Put(Label("请补充以下需求"));
            foreach(var q in project.A("questions"))p.Put(QuestionText(q.S("question")).Gap(0,6));
            p.Put(Btn("答复架构师",Clarify,"send","primary").Gap(0,8,0,10));
        }
        Add("分批进度",n.S("batch_progress"));
        Add("执行错误",n.S("error"));
        if(project.B("collaboration")&&n.A("paths").Count>0){
            if(n["receipt"] is JsonNode r){
                p.Put(Label("工程交接  ·  第 "+n.I("edition")+" 版"),Desc(r.A("reads").Count==0?"独立提交":"已读取 "+r.A("reads").Count+" 个前置文件"));
                Add("接口决策",r.S("decision"));
            }else{
                var wait=workers.Where(m=>n.Keys("depends").Contains(m.S("id"))&&m.S("state")!="done");
                Add("等待交接",Join(wait.Select(m=>m.S("title"))));
            }
            var req=project.A("requests").LastOrDefault(x=>x.S("to")==key||x.S("from_task")==key);
            if(req!=null){
                Add(req["answered"]==null?"协作请求":"已交接",req.S("reason"));
                Add("回复",req.S("answer"));
            }
            p.Put(Btn("查看交接记录",Handoffs,"layers-3","bare").Gap(0,6));
        }
        Add("任务说明",n.S("brief"));Add("验收要求",n.S("check"));Add("备注",n.S("note"));
        Add("前置任务",Join(nodes.Where(m=>n.Keys("depends").Contains(m.S("id"))).Select(m=>m.S("title"))));
        if(n.A("paths").Count>0)p.Put(Label("负责文件"),Mono(string.Join("\n",n.Keys("paths"))));
        Add("已用技能",Join(n.Keys("used_skills")));
        if(key=="plan")Add("接口约定",project.S("contract"));
        if(selected!=""||st!="rejected"){
        Add("交付说明",result.S("summary"));Add("验证记录",result.S("verification"));Add("风险",result.S("risks"));Add("仍需验证",result.S("pending"));
        }
        if(result?["suggestion"] is JsonNode s){
            Add("工具建议",s.S("reason"));p.Put(Btn("核对工具参数",()=>Operation(s.S("action"),s.Keys("values")),"sliders-horizontal").Gap(0,8));
        }
        if(result.A("files").Count>0)p.Put(Btn("查看交付",()=>Go("files"),"files").Gap(0,12));
        if(n.A("paths").Count>0&&!IsRunning&&project.S("status")!="done")p.Put(Btn("删除任务",()=>DeleteNode(n),"trash-2","danger").Gap(0,14));
        if(n.A("paths").Count>0){
            var applicable=meta.Map("tools").Select(e=>e.Value).Where(t=>t.S("path")!=""&&t.Keys("roles").Contains(n.S("role"))&&
                project.A("modules").Any(m=>t.Keys("matches").Contains(m.S("family")))).ToList();
            if(applicable.Count>0){
                p.Put(Label("岗位软件"));
                foreach(var tool in applicable){
                    var k=tool.S("id");
                    p.Put(Tap(Row(null,Txt(tool.S("name"),12.5),Ui.Icon("chevron-right",14,Muted)),()=>{
                        if(k=="ssh")Go("devices");else ToolDetail(tool);
                    },Paper,Line,8).Gap(0,3));
                }
            }
        }
        if(n.I("attempt")>0){
            recentEvents=V();
            for(int i=0;i<4;i++)recentEvents.Put(Mono("").Gap(0,6),Desc(""));
            p.Put(Label("最近动态"),recentEvents);
            UpdateRecent(key);
        }
        return p;
    }
}
