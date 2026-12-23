using System.Windows.Media.Imaging;

namespace Rosette;

public partial class Shell {
    const string Divider="* 5 V 分压示例\nV1 vin 0 DC 5\nR1 vin vout 1k\nR2 vout 0 1k\n.end";
    (FrameworkElement view,Func<object> read) VoltageTest(JsonNode data,bool example=false,string circuit=""){
        var parts=data.S("command").Split(' ',2);
        var analysis=Select(new[]{("op","直流工作点"),("dc","直流扫描"),("tran","瞬态分析")},parts[0]).Wide(138);
        var args=Input(parts.Length>1?parts[1]:"",1,90);
        var note=Desc("");
        void Explain(){
            var mode=analysis.Key();
            args.Visibility=mode=="op"?Visibility.Collapsed:Visibility.Visible;
            note.Text=mode switch{
                "dc"=>"依次填写电源、起点、终点和步长，例如 V1 0 5 0.5",
                "tran"=>"依次填写时间步长和结束时间，例如 1u 2m",
                _=>"读取电路稳定后的节点电压。"};
        }
        Explain();
        analysis.SelectionChanged+=(_,_)=>{args.Clear();Explain();};
        var node=Input(example?"vout":data.S("node"),1,23).Wide(115);
        var metric=Select(new[]{("last","末值"),("min","最小值"),("max","最大值"),("mean","采样均值"),("pp","峰峰值")},data.S("metric")).Wide(118);
        var low=Input(example?"2.49":data.S("low"),1,22).Wide(109);
        var high=Input(example?"2.51":data.S("high"),1,22).Wide(109);
        var needs=project.A("requirements").Where(r=>r.S("method")=="tool"&&circuit!=""&&r.Keys("evidence").Contains(circuit)).ToList();
        var requirement=Select(new[]{("","不关联具体验收项")}.Concat(needs.Select(r=>(r.S("id"),r.S("id")+"    "+r.S("title")))),data.S("requirement"));
        requirement.Visibility=needs.Count==0?Visibility.Collapsed:Visibility.Visible;
        var panel=V(Label("分析方式"),Row(analysis.Gap(0,0,10),args),note,Label("关联功能验收"),requirement,
            Wrap(V(Label("测量节点"),node).Gap(0,0,12),V(Label("统计量"),metric).Gap(0,0,12),
                 V(Label("下限  /  V"),low).Gap(0,0,12),V(Label("上限  /  V"),high)));
        return (panel,()=>requirement.Key()==""?(object)new{command=analysis.Key()=="op"?"op":analysis.Key()+" "+args.Text.Trim(),
            node=node.Text.Trim(),metric=metric.Key(),low=low.Text.Trim()}:
            new{command=analysis.Key()=="op"?"op":analysis.Key()+" "+args.Text.Trim(),
            node=node.Text.Trim(),metric=metric.Key(),low=low.Text.Trim(),high=high.Text.Trim(),requirement=requirement.Key()});
    }

    void MultisimDialog(){
        if(workspace==""){Notice("请先设置产品工作区。");return;}
        var source=Input(Divider,6,16000);
        source.FontFamily=Mono("").FontFamily;
        var profile=VoltageTest(null,true);
        var runtime=meta["multisim"];
        var status=Txt("",13,Wine,false,true).Gap(0,10);
        var file=Btn("读取 .cir",()=>{
            var path=Open("SPICE 电路网表|*.cir",workspace);
            if(path==null)return;
            Run(async()=>{
                var r=await engine.Call("circuit_source",new{root=workspace,native=path});
                source.Text=r.S("body");
                status.Text="已载入网表，请按电路调整下方的测量条件。";
            });
        },"folder-open","bare");
        var form=V(Row(null,Txt("SPICE 网表",15,Ink,true),file),source,
            Desc("支持 R、L、C 和独立电源，使用 0 接地。分析方式在下方设置。"),profile.view,
            Rule().Gap(0,17,0,12),Desc(runtime.S("message")),
            Desc("将调用本机 Multisim，可能短暂显示窗口。结果另存至工作区的 ToolRuns 目录。"),status);
        async void Start(){
            var job=Guid.NewGuid().ToString("N");
            var request=new{id=job,root=workspace,body=source.Text,test=profile.read()};
            if(form.Parent is Border parent)parent.Child=null;
            var title=Txt("正在核对电路",16,Ink,true,true);
            var cancel=Btn("停止仿真",async()=>{
                try{await engine.Call("simulation_status",new{id=job,cancel=true});title.Text="正在停止…";}
                catch(Exception ex){Notice(ex.Message);}
            },"pause");
            Dialog("Multisim 电路仿真",V(title,Desc("运行期间可以关闭此面板。文件会保存在工作区。"),cancel.Gap(0,14)),width:540);
            var host=Sheet.Child;
            try{
                var running=engine.Call("circuit_run",request);
                while(!running.IsCompleted&&host==Sheet.Child){
                    await Task.WhenAny(running,Task.Delay(600));
                    if(running.IsCompleted)break;
                    var progress=await engine.Call("simulation_status",new{id=job});
                    if(progress.S("stage")!="")title.Text=progress.S("stage");
                }
                var result=await running;
                if(host!=Sheet.Child){Notice("Multisim · "+(result.I("exit")==0?"达标":"超出范围")+" · "+result.S("summary")+" · "+result.S("folder"));return;}
                Dialog("Multisim 仿真结果",SimulationResult(result),"调整参数",Show,640,"settings-2");
            }catch(Exception ex){
                if(host!=Sheet.Child){Notice(ex.Message);return;}
                Show();status.Text=ex.Message;
            }
        }
        void Show()=>Dialog("Multisim 电路仿真",form,"绘图并仿真",Start,640,"play");
        Show();
    }

    FrameworkElement SimulationResult(JsonNode unit){
        var ok=unit.I("exit")==0;
        var condition=unit["test"];
        var root=Path.Combine(workspace,unit.S("folder"));
        var panel=V(Row(null,Txt(unit.S("summary"),15,Ink,true,true),Ui.Tag(ok?"达标":"超出范围",ok).Gap(12)),
            Desc($"{unit.S("version")}    ·    {unit.I("components")} 个元件    ·    已核对 {unit.I("pins")} 个引脚"));
        if(unit.B("preview")){
            var image=new Image{MaxHeight=310,Stretch=Stretch.Uniform};
            var hint=Desc("读取 Multisim 原理图…");
            var preview=Section("原理图预览",V(hint,image),unit.A("trace").Count<2);
            async void Load(){
                try{
                    var r=await engine.Call("circuit_preview",new{root=workspace,folder=unit.S("folder"),digest=unit["hashes"].S("schematic.png")});
                    using var stream=new MemoryStream(Convert.FromBase64String(r.S("png")));
                    var source=BitmapFrame.Create(stream,BitmapCreateOptions.None,BitmapCacheOption.OnLoad);
                    CheckDimensions(source);image.Source=source;
                    hint.Visibility=Visibility.Collapsed;
                }catch(Exception e){hint.Text=e.Message;}
            }
            if(preview.IsExpanded)Load();
            preview.Expanded+=(_,_)=>{if(image.Source==null)Load();};
            panel.Put(preview.Gap(0,6));
        }
        if(unit.A("trace").Count>=2){
            var points=unit.A("trace").Select(p=>new Point(p[0].GetValue<double>(),p[1].GetValue<double>())).ToArray();
            var canvas=new Canvas{Background=C(Paper),Height=148,ClipToBounds=true};
            void Plot(){
                canvas.Children.Clear();
                double w=canvas.ActualWidth-92,h=98,min=points.Min(p=>p.Y),max=points.Max(p=>p.Y);
                double first=points[0].X,span=points[^1].X-first;
                if(w<70||span==0)return;
                if(min==max){min-=.01;max+=.01;}
                void Add(FrameworkElement el,double x,double y){
                    Canvas.SetLeft(el,x);Canvas.SetTop(el,y);canvas.Put(el);
                }
                for(int i=0;i<=2;i++){
                    Add(Rule().Wide(w),64,14+i*h/2);
                    Add(Txt((max-(max-min)*i/2).ToString("G4")+" V",11,Muted),4,5+i*h/2);
                }
                var curve=new System.Windows.Shapes.Polyline{Stroke=C(Wine),StrokeThickness=2,StrokeLineJoin=PenLineJoin.Round};
                foreach(var p in points)curve.Points.Add(new Point(w*(p.X-first)/span,h*(max-p.Y)/(max-min)));
                Add(curve,64,14);
                string axis=condition.S("command").StartsWith("tran")?"时间 / s":condition.S("command").StartsWith("dc i")?"电流 / A":"电压 / V";
                Add(Txt(first.ToString("G4"),11,Muted),60,118);
                Add(Txt(axis,11,Muted),40+w/2,118);
                Add(Txt(points[^1].X.ToString("G4"),11,Muted),44+w,118);
            }
            canvas.SizeChanged+=(_,_)=>Plot();
            panel.Put(canvas.Gap(0,11));
        }
        panel.Put(Mono(condition.S("command")+"    ·    "+unit.S("folder")).Gap(0,10),
            Wrap(Btn("打开原理图",()=>Launch("multi",Path.Combine(root,"circuit.ms14")),"arrow-up-right","rose").Gap(0,10,8),
            Btn("数据与日志",()=>Reveal(root),"folder-open").Gap(0,10)));
        return panel;
    }
}
