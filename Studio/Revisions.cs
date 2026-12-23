using System.Text.Json;
using System.Text.Encodings.Web;

namespace Rosette;

public partial class Shell {
    void ImportProject(){
        var path=Input("",1,600,true);var ws=RootPicker(workspace);
        var goal=Input("检查现有工程，修复可复现的问题并保留原有功能。",2,2000);
        var preview=V();var detail=Input("",6,200000,true);
        var filter=Input("",1,100);
        var selection=new HashSet<string>();
        var files=V();var count=Txt("",13,Wine,true);
        JsonNode info=null;
        void Count()=>count.Text="已选 "+selection.Count+" / "+info.A("rows").Count;
        void Display(){
            files.Children.Clear();
            foreach(var row in info.A("rows").Where(r=>r.S("path").Contains(filter.Text,StringComparison.OrdinalIgnoreCase))
                     .OrderByDescending(r=>r.B("entry")).Take(100)){
                var name=row.S("path");
                var check=Check("",selection.Contains(name));
                check.Checked+=(_,_)=>{selection.Add(name);Count();};
                check.Unchecked+=(_,_)=>{selection.Remove(name);Count();};
                files.Put(Row(check,Txt(name,13,row.B("entry")?Wine:Ink,row.B("entry")).Hint(name),
                    H(Txt(Role(row.S("role")),12,Muted),Btn("预览",()=>Run(async()=>{
                        var data=await engine.Call("index_file",new{digest=info.S("digest"),path=name});
                        detail.Text=data.S("body");detail.ScrollToHome();
                    }),"file-text","bare"))));
            }
            Count();
        }
        filter.TextChanged+=(_,_)=>{if(info!=null)Display();};
        void Lookup(string source){
            if(source==null)return;
            Run(async()=>{
                path.Text=source;preview.Children.Clear();selection.Clear();info=null;
                info=await engine.Call("index",new{native=source});
                foreach(var r in info.A("rows"))selection.Add(r.S("path"));
                detail.Text="";filter.Text="";
                preview.Put(Label(info.S("title")+"    /    "+info.S("source")+"   "+ShortDigest(info.S("git"))),
                    Desc("已排除 "+info.S("ignored")+" 份不支持或可能含敏感信息的文件。另有 "+info.A("native").Count+" 份原生资料仅索引。可按路径筛选，每次显示前 100 项。"),
                    Row(count,filter.Gap(12),H(Btn("全选",()=>{selection.UnionWith(info.A("rows").Select(r=>r.S("path")));Display();},"","bare"),
                        Btn("清空",()=>{selection.Clear();Display();},"","bare"))),Scroll(files).Tall(185).Gap(0,6),detail.Gap(0,7));
                Display();
            });
        }
        Dialog("接手工程",V(Desc("选择源码目录、Git 工作副本、工程入口或 ZIP。选入口文件时会索引它所在的文件夹。不会运行导入的代码。"),
            Row(null,path,H(Btn("目录",()=>Lookup(Folder(workspace)),"folder-open").Gap(6),Btn("工程或 ZIP",()=>Lookup(Open(dir:workspace)),"files").Gap(6))),
            preview,Label("接手目标"),goal,Label("保存副本的产品工作区"),ws.widget,
            Txt("确认后只建立本机副本。派工时，勾选的文件可能发给模型，请先核对内容。",13,Wine,false,true).Gap(0,12)),
            "建立副本",()=>{
                if(info==null||selection.Count==0||ws.field.Text==""){Notice("请选择文件及产品工作区。");return;}
                Run(async()=>{
                    var result=await engine.Call("intake",new{digest=info.S("digest"),selected=selection.ToArray(),workspace=ws.field.Text,goal=goal.Text,confirmed=true});
                    Dismiss();page="acceptance";await Refresh(true,result.S("id"));
                });
            },775);
    }
    void Versions()=>Run(async()=>{
        var data=await engine.Call("history",new{id=pid,rev=revision});
        var items=V(Txt(project.S("title"),17,Ink,true,true),Desc("版本记录保留本轮源码、任务、检查结果和产物引用。恢复前会先保留当前版本。"));
        if(CanEditPlan){
            var label=Input("",1,150);
            items.Put(Row(null,label,Btn("保存里程碑",()=>SaveChange("milestone",new{id=pid,rev=revision,label=label.Text}),"plus","primary").Gap(8)).Gap(0,10,0,12));
        }
        if(project["intake"]!=null){
            var report=data["diagnostics"];
            foreach(var (key,name) in new[]{("baseline","导入时已有"),("new","本轮新增"),("remaining","仍存在"),("resolved","已解决")}){
                var rows=report.A(key);
                items.Put(Section(name+"   "+rows.Count,V(rows.Select(i=>Desc(i.S("reason"))).ToArray())).Gap(0,8));
            }
        }
        if(data.A("items").Count==0)items.Put(Desc("暂无历史版本。开始修改或返工后会自动保留基线。"));
        foreach(var r in data.A("items")){
            var number=r.I("rev");
            items.Put(ListItem("history",r.When("time")+"  ·  第 "+number+" 版",r.S("label")+"   ·   "+r.I("count")+" 份文件",
                H(Btn("对比",()=>CompareVersion(number),"git-fork"),CanEditPlan?Btn("恢复",()=>Ask("恢复第 "+number+" 版？",
                "当前版本会另存。过期的设备授权和模型会话会清除，原目录保持不变。","恢复副本",
                ()=>SaveChange("restore_revision",new{id=pid,rev=revision,revision=number,confirmed=true})),"undo-2","bare").Gap(6):null)));
        }
        Dialog("版本记录",items,width:745);
    });
    void CompareVersion(int number)=>Run(async()=>{
        var data=await engine.Call("diff",new{id=pid,rev=revision,revision=number});
        var view=V(Desc($"第 {number} 版到当前版本，共 {data.A("items").Count} 处文件变化。选择已修改的文件可取回旧版内容。"));
        var selected=new Dictionary<string,CheckBox>();
        var bases=new Dictionary<string,string>();
        var patch=Input("",10,90000,true);
        patch.FontFamily=new FontFamily("Cascadia Mono,Consolas,Microsoft YaHei UI");
        foreach(var row in data.A("items")){
            var name=row.S("path");
            var check=Check("",false);
            check.IsEnabled=CanEditPlan&&row.S("change")=="修改";
            selected[name]=check;bases[name]=row.S("after");
            string category=row.S("category") switch{"comment"=>"注释或排版","interface"=>"接口变化",_=>"实现变化"};
            view.Put(Row(check,V(Txt(name,14,Ink,true,true),Desc(row.S("change")+" · "+category+"   影响 "+Join(row.Keys("affected")))),
                Btn("查看差异",()=>Run(async()=>{
                    var detail=await engine.Call("diff",new{id=pid,rev=revision,revision=number,path=name});
                    patch.Text=detail.S("diff");patch.ScrollToHome();patch.BringIntoView();
                }),"file-code-2")).Gap(0,7));
        }
        view.Put(patch.Gap(0,7));
        Dialog("比较工程版本",view,CanEditPlan?"取回所选文件":"",()=>{
            var paths=selected.Where(t=>t.Value.IsChecked==true).Select(t=>t.Key).ToArray();
            if(paths.Length==0){Notice("先选择要取回的文件。");return;}
            SaveChange("merge_revision",new{id=pid,rev=revision,revision=number,paths,bases,confirmed=true});
        },760);
    });
    void AddAssignment(){
        var role=Select(roleIds.Select(k=>(k,Role(k))));
        var modules=Select(project["quality"].A("modules").Select(r=>(r.S("id"),r.S("id")+"  "+r.S("name"))).Append(("new","添加新模块")));
        var extra=Modules("apps");
        extra.widget.Visibility=Visibility.Collapsed;
        modules.SelectionChanged+=(_,_)=>extra.widget.Visibility=modules.Key()=="new"?Visibility.Visible:Visibility.Collapsed;
        var name=Input("",1,60);var stage=Input("实现",1,40);var subsystem=Input("",1,60);
        var brief=Input("",3,4000);var check=Input("",2,1400);var files=Input("",3,3500);
        var deps=workers.ToDictionary(t=>t.S("id"),t=>Check(t.S("id")+" "+Brief(t.S("title"),12)).Gap(0,5,12,4));
        var prefix=Txt("",13,Muted);
        void ShowPrefix()=>prefix.Text="每行一个相对路径，自动归入 "+role.Key()+"/";
        role.SelectionChanged+=(_,_)=>ShowPrefix();ShowPrefix();
        Dialog("增补专业任务",V(Label("模块与负责人"),Row(null,modules,role.Wide(175).Gap(10)),extra.widget,
            Label("阶段、子系统和任务名称"),Row(H(stage.Wide(92),subsystem.Wide(143).Gap(8)),name.Gap(8)),
            Label("具体要求"),brief,Label("验收条件"),check,Label("新增文件"),prefix,files.Gap(0,6),
            Label("依赖哪些任务"),Wrap(deps.Values.ToArray()),Desc("已完成的独立模块会保留，新任务等待你确认派工。")),"添加任务",()=>{
            var paths=files.Text.Split(['\r','\n'],StringSplitOptions.RemoveEmptyEntries|StringSplitOptions.TrimEntries)
                .Select(k=>k.StartsWith(role.Key()+"/")?k:role.Key()+"/"+k).ToArray();
            bool append=modules.Key()=="new";
            if(append&&extra.read().Length!=1){Notice("一次请添加一个模块。");return;}
            SaveChange("add_task",new{id=pid,rev=revision,role=role.Key(),title=name.Text,stage=stage.Text,subsystem=subsystem.Text==""?name.Text:subsystem.Text,
                module=append?"M"+(project["quality"].A("modules").Count+1):modules.Key(),new_module=append?extra.read().Single():null,
                paths,brief=brief.Text,check=check.Text,depends=deps.Where(k=>k.Value.IsChecked==true).Select(k=>k.Key).ToArray(),confirmed=true});
        },750);
    }
    void EditDependencies(){
        var view=V(Desc("每个任务只能引用排列在前的任务。修改依赖后，仅受影响的任务和总审查会重做。接口双方必须保留直接依赖。"));
        var choices=new Dictionary<string,Dictionary<string,CheckBox>>();
        foreach(var task in workers.Skip(1)){
            var key=task.S("id");
            var deps=workers.TakeWhile(t=>t!=task).ToDictionary(t=>t.S("id"),t=>Check(t.S("id")+" "+Brief(t.S("title"),11),task.Keys("depends").Contains(t.S("id"))).Gap(0,4,16,5));
            choices[key]=deps;
            view.Put(Label(key+"    "+task.S("title")),Wrap(deps.Values.ToArray()),Rule().Gap(0,6));
        }
        Dialog("调整任务依赖",view,"应用并重新核对",()=>{
            var edges=choices.ToDictionary(i=>i.Key,i=>i.Value.Where(x=>x.Value.IsChecked==true).Select(x=>x.Key).ToArray());
            SaveChange("dependencies",new{id=pid,rev=revision,edges,confirmed=true});
        },680);
    }
    static readonly JsonSerializerOptions readableJson=new(){WriteIndented=true,Encoder=JavaScriptEncoder.UnsafeRelaxedJsonEscaping};
    void EditCriteria(){
        var view=V(Desc("修改会保留旧版、清除旧证据，并要求重新确认派工。所有功能要求都需独立验证。"));
        var requirements=V();
        var rows=new List<Func<object>>();
        var keys=new HashSet<string>();
        void Add(JsonNode item){
            var key=item.S("id");
            if(key=="")key=Enumerable.Range(1,999).Select(i=>"R"+i).First(k=>!keys.Contains(k));
            keys.Add(key);
            var owner=Select(workers.Select(t=>(t.S("id"),t.S("id")+"  "+Role(t.S("role")))),item.S("owner"));
            var method=Select([("manual","人工复核"),("runtime","运行测试"),("files","清单核对"),("interface","接口比对"),("tool","工程工具"),("device","实物测试")],item.S("method"));
            var type=Select([("functional","功能"),("performance","性能"),("interface","接口"),("delivery","文件交付"),("safety","安全"),("compliance","合规")],item.S("kind"));
            var title=Input(item.S("title"),1,180);var accept=Input(item.S("acceptance"),2,1200);
            var essential=Check("必测",item.S("severity")!="should");
            var paths=V();
            var checks=new Dictionary<string,CheckBox>();
            void Change(){
                checks.Clear();paths.Children.Clear();
                foreach(var path in workers.First(t=>t.S("id")==owner.Key()).Keys("paths")){
                    var control=Check(Brief(path,58),item.Keys("evidence").Contains(path)).Hint(path);
                    checks[path]=control;paths.Put(control.Gap(0,4));
                }
            }
            owner.SelectionChanged+=(_,_)=>Change();Change();
            Func<object> read=()=>new{id=key,title=title.Text,kind=type.Key(),owner=owner.Key(),method=method.Key(),severity=essential.IsChecked==true?"must":"should",
                                      acceptance=accept.Text,evidence=checks.Where(c=>c.Value.IsChecked==true).Select(c=>c.Key).ToArray()};
            var row=V();
            row.Put(Row(Txt(key,13,Wine,true).Wide(44),title,Btn("",()=>{rows.Remove(read);requirements.Children.Remove(row);keys.Remove(key);},"trash-2","bare")),
                    Wrap(owner.Wide(160),type.Wide(115).Gap(8),method.Wide(119).Gap(8),essential.Gap(15)).Gap(0,9),Label("通过条件"),accept,Label("核对文件"),paths,Rule().Gap(0,12,0,12));
            rows.Add(read);requirements.Put(row);
        }
        foreach(var r in project.A("requirements"))Add(r);
        if(!rows.Any())Add(null);
        var interfaces=Input(project.A("interfaces").ToJsonString(readableJson),7,150000);
        var tests=Input(project.A("cases").ToJsonString(readableJson),7,160000);
        var reason=Input("",2,600);var reset=Check("原测试断言有误，批准重新建立基线");
        view.Put(requirements,Btn("添加验收项",()=>Add(null),"plus","rose"),
            Section("接口定义",V(Desc("按 I1 编号，指定 name、producer、consumer、value、unit 及双方 source 文件。"),interfaces)).Gap(0,12),
            Section("固定运行用例",V(Desc("每个运行需求至少两种输入和输出。填写 requirement、entry、stdin、expected、exit。"),tests)).Gap(0,12),
            Label("修改理由"),reason,reset.Gap(0,10));
        Dialog("修改验收依据",view,"保存并重新核对",()=>{
            try{
                SaveChange("criteria",new{id=pid,rev=revision,confirmed=true,reason=reason.Text,reset_benches=reset.IsChecked==true,
                    requirements=rows.Select(f=>f()).ToArray(),interfaces=JsonNode.Parse(interfaces.Text),cases=JsonNode.Parse(tests.Text)});
            }catch(JsonException){Notice("接口或运行用例格式有误。");}
        },730);
    }
    FrameworkElement AdvancedActions()=>V();
}
