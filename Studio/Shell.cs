using System.ComponentModel;
using System.Windows.Shell;
using Microsoft.Win32;
using System.Text.Json;
using System.Windows.Controls.Primitives;

namespace Rosette;

public partial class Shell:Window{
    readonly string test;
    readonly string root=AppContext.BaseDirectory;
    readonly CancellationTokenSource stop=new();
    EngineClient engine;
    Scheduler planner;
    Task planning;
    readonly DispatcherTimer ticker=new(){Interval=TimeSpan.FromMilliseconds(1200)};
    readonly DispatcherTimer hide=new(){Interval=TimeSpan.FromSeconds(4)};
    JsonNode meta,project,deviceInfo;
    JsonArray projects=new(),trash=new();
    string page="home",selected="",deviceRoot;
    string pid=>project.S("id");
    string workspace=>project.S("workspace")!=""?project.S("workspace"):meta.S("root");
    bool busy,ticking,exiting,closing;
    int revision=>project.I("rev");
    int tick=0;
    double scale=1;
    bool yahei=true,dark;
    double uiScale=1;
    static readonly FontFamily SystemFace=new("Segoe UI, Microsoft YaHei UI, Microsoft YaHei");
    static readonly FontFamily NotoFace=new("Segoe UI, Noto Sans SC, Microsoft YaHei UI");
    string preferences=>Path.Combine(test??DataFolder,"display.json");
    static readonly (string id,string icon,string label)[] tabs=[
        ("home","house","项目首页"),("flow","workflow","协作画布"),("acceptance","shield-check","工程验收"),("files","files","交付文件"),("log","history","运行记录"),("skills","puzzle","项目技能"),
        ("lessons","book-open","项目复盘"),("people","users-round","专业团队"),("templates","file-text","文档模板"),("tools","layers-3","软件支持"),("devices","cable","设备连接"),("space","folder-open","产品工作区"),("trash","trash-2","回收站")];
    static string State(string s)=>s switch{"fixqueued"=>"待修复","fixing"=>"修复中","assigning"=>"分配中","optimizing"=>"功能优化中","repairing"=>"自动修复中","coordinating"=>"架构师协调中","rechecking"=>"独立复审中","checking"=>"集成检查中","simulating"=>"工程仿真中","building"=>"构建中","input"=>"待补充资料","build"=>"待核对构建","limit"=>"修复已暂停","tool"=>"待配置工具","budget"=>"预算已用完","evidence"=>"待补证据","clarifying"=>"待答复","planning"=>"规划中","approval"=>"待确认方案","working"=>"执行中","ready"=>"待验收","done"=>"已验收","submitted"=>"已提交","approved"=>"已确认","planned"=>"已拟定","returned"=>"需修改","rejected"=>"未通过","passed"=>"已通过","blocked"=>"待补交付","active"=>"进行中","paused"=>"已暂停","stopping"=>"停止中","changes"=>"待修改","failed"=>"需处理",_=>"等待中"};
    string Role(string id)=>meta?["roles"]?[id]?[0].S()??id;
    string RoleIcon(string id)=>meta?["roles"]?[id]?[1].S()??"users-round";
    bool Modal=>Shade.Visibility==Visibility.Visible;
    bool IsRunning=>project.S("status") is "planning" or "working" or "stopping";
    public Shell(string path){
        test=path;
        ReadDisplay();
        SetPalette(dark);
        InitializeComponent();
        FontFamily=yahei?SystemFace:NotoFace;
        UpdateThemeButton();
        if(test!=null){ShowInTaskbar=false;WindowStartupLocation=WindowStartupLocation.Manual;Left=-4800;Top=-3800;}
        else{
            Width=Math.Min(Width,SystemParameters.WorkArea.Width-36);
            Height=Math.Min(Height,SystemParameters.WorkArea.Height-32);
            if(SystemParameters.WorkArea.Width<1030||SystemParameters.WorkArea.Height<680)WindowState=WindowState.Maximized;
        }
        Brand.Content=H(Mark(38),Serif("Rosette",25,true).Gap(8,0,0,2));
        void RebuildFrame(){
            WindowButtons.Children.Clear();
            foreach(var (key,title,fn) in new (string,string,Action)[]{
             ("minus","最小化",()=>SystemCommands.MinimizeWindow(this)),
             (WindowState==WindowState.Maximized?"copy":"square",WindowState==WindowState.Maximized?"还原":"最大化",()=>{if(WindowState==WindowState.Maximized)SystemCommands.RestoreWindow(this);else SystemCommands.MaximizeWindow(this);}),
             ("x","关闭",Close)}){
                var b=Btn("",fn,key,"bare").Wide(40).Tall(32).Hint(title);
                b.Margin=new Thickness(0,0,3,0);WindowButtons.Put(b);
            }
        }
        RebuildFrame();
        StateChanged+=(_,_)=>RebuildFrame();
        SizeChanged+=(_,_)=>LayoutForSize();
        hide.Tick+=(_,_)=>{hide.Stop();ToastHost.Visibility=Visibility.Collapsed;};
        ticker.Tick+=async (_,_)=>await Poll();
        updateTimer.Tick+=async (_,_)=>await CheckUpdates(false);
        PreviewKeyDown+=(_,e)=>{
            if(e.Key==Key.Escape&&Modal&&!busy){Dismiss();e.Handled=true;return;}
            if(busy||meta==null||Modal||Keyboard.Modifiers!=ModifierKeys.Control)return;
            if(e.Key==Key.N||(e.Key==Key.Enter&&page=="home")){Create();e.Handled=true;}
        };
        Body.Content=Empty("Rosette","正在读取工程环境…").Gap(36,32,36,32).Tall(120);
        Closing+=ClosingApp;
        Loaded+=async (_,_)=>{
            try{
                if(test==null&&Installed&&!Directory.Exists(DataFolder)){
                    if(!await ChooseMigration())return;
                    ReadDisplay();SetPalette(dark);UpdateThemeButton();FontFamily=yahei?SystemFace:NotoFace;
                }
                engine=new EngineClient(root,DataFolder,test!=null);
                LayoutForSize();
                meta=await engine.Call("info");
                await Refresh(true);
                planner=new Scheduler(engine);
                planner.Fault+=msg=>Dispatcher.BeginInvoke(()=>Notice("调度已暂停。"+msg));
                planning=planner.Run(stop.Token);
                if(test!=null)await Test();
                else{
                    LoadCompanions();ticker.Start();
                    ReadUpdateResult();
                    if(!File.Exists(WelcomeMarker))Welcome();
                    else ScheduleChecks();
                }
            }catch(Exception ex){if(test!=null)Fail(ex);else Body.Content=Empty("无法启动执行服务",ex.Message).Gap(30,30,30,30);}
        };
    }
    void LayoutForSize(){
        if(Surface==null||ActualWidth<1)return;
        var zoom=Math.Max(.75,Math.Min(scale,Math.Min(ActualWidth/875,ActualHeight/515)));
        if(Math.Abs(uiScale-zoom)>.0001){
            uiScale=zoom;
            Surface.LayoutTransform=zoom==1?Transform.Identity:new ScaleTransform(zoom,zoom);
        }
        RailSize.Width=new GridLength(ActualWidth/zoom<1080?184:210);
        var compact=ActualHeight/zoom<665;
        Brand.Height=compact?59:76;
        if(compact!=tightRail){tightRail=compact;if(meta!=null)Sidebar();}
        FitHome();
        Sheet.MaxWidth=Math.Max(300,ActualWidth/zoom-46);Sheet.MaxHeight=Math.Max(260,ActualHeight/zoom-46);
        var chrome=WindowChrome.GetWindowChrome(this);
        if(chrome!=null&&!chrome.IsFrozen)chrome.CaptionHeight=43*zoom;

    }
    async void ClosingApp(object sender,CancelEventArgs e){
        if(exiting)return;
        e.Cancel=true;
        if(closing)return;
        if(busy){Notice("请等当前操作完成后退出。");return;}
        if(migrationChoice!=null){migrationChoice.TrySetResult(false);return;}
        closing=true;
        try{
            if(engine?.Connected==true&&test==null){
                var r=await engine.Call("canClose");
                if(r.B("hardware")){Notice("请等工程工具运行结束后退出。");return;}
                if((r.B("running")||projects.Any(x=>x.S("status") is "planning" or "working"))&&
                   MessageBox.Show(this,"关闭会暂停当前任务，下次可继续。确认退出？","Rosette",MessageBoxButton.YesNo)!=MessageBoxResult.Yes)return;
            }
        }catch(Exception){}finally{closing=false;}
        exiting=true;ticker.Stop();updateTimer.Stop();strip?.Close();pet?.Close();stop.Cancel();
        await transferTask;
        if(planning!=null)await planning;
        await Task.Run(()=>engine?.Dispose());
        try{await Task.Run(StartInstaller);}
        catch(Exception ex){MessageBox.Show(this,"未能启动更新，原程序已保留。\n"+ex.Message,"Rosette");}
        _=Dispatcher.BeginInvoke(Close);
    }
    async Task Poll(){
        if(ticking||exiting)return;
        var minimized=WindowState==WindowState.Minimized;
        if((minimized||Modal||busy)&&strip==null&&pet==null)return;
        ticking=true;
        try{
            if(Modal||busy){
                if(IsRunning){
                    var id=pid;
                    var snapshot=await engine.Call("state?id="+id);
                    if(pid==id)UpdateCompanions(snapshot["project"]);
                }
                return;
            }
            if(projects.Any(p=>p.S("status") is "working" or "planning" or "stopping"))await Refresh(false);
            if(!minimized&&++tick%3==1)await DevicesUpdate(false);
        }catch(Exception e){Notice(e.Message);if(!engine.Connected)ticker.Stop();}
        finally{ticking=false;}
    }
    long stamp;
    async Task Refresh(bool force=true,string target=null){
        long id=++stamp;
        var r=await engine.Call("state?id="+(target??pid)+"&rev="+(force?"":revision.ToString()));
        if(id!=stamp||(!force&&(busy||Modal)))return;
        var before=project;
        projects=r.A("projects");trash=r.A("trash");
        var old=pid;
        if(projects.Count==0)project=null;
        else if(r["project"]!=null)project=r["project"];
        else if(!projects.Any(p=>p.S("id")==pid)){await Refresh(true,"");return;}
        UpdateCompanions(project);
        if(old!=pid){selected="";zoom=1;pan=new Vector();asList=project.A("nodes").Count>8;overviewGraph=false;ClearSkillEdits();}
        if(before.A("nodes").Count<=8&&project.A("nodes").Count>8)asList=true;
        if(force||old!=pid){Render();return;}
        if(page=="home"){UpdateRecentProjects();return;}
        if(r["project"]==null||Modal)return;
        if(page=="flow"){
            if(SamePlan(before))UpdateFlow(before);
            else Render();
        }else if(page=="lessons"&&(before.A("incidents").Count!=project.A("incidents").Count||before.S("status")!=project.S("status")))RefreshPage(Lessons());
        else if(page=="log")AppendHistory(before);
        else if(page=="acceptance")RefreshPage(AcceptancePage());
        else if(page=="files"&&(!SamePlan(before)||before.S("status")!=project.S("status")||
            before.A("nodes").Zip(nodes).Any(pair=>pair.First.S("state")!=pair.Second.S("state"))))RefreshPage(Files());
        else if(page=="skills"&&(!SamePlan(before)||before.S("status")!=project.S("status")))RefreshPage(Skills());
    }
    async void Run(Func<Task> body){
        if(busy)return;busy=true;
        var host=Sheet.Child;
        if(host!=null)host.IsEnabled=false;
        try{await body();}
        catch(Exception ex){Notice(ex.Message);if(test!=null)File.AppendAllText(Path.Combine(test,"ui-errors.txt"),ex+"\n");}
        finally{if(host!=null)host.IsEnabled=true;busy=false;}
    }
    void Notice(string s){Message.Text=s;ToastHost.Visibility=Visibility.Visible;hide.Stop();hide.Start();}
    void Go(string to){if(busy||Modal||page==to)return;page=to;Render();}
    TextBlock deviceLink;
    void UpdateDeviceCount(){
        int count=workspace==deviceRoot?deviceInfo.A("devices").Count(Connected):0;
        if(deviceLink!=null)deviceLink.Text="设备连接"+(count>0?"    "+count+" 在线":"");
    }
    bool tightRail;
    void Sidebar(){
        Nav.Children.Clear();Footer.Children.Clear();
        var create=Btn("新建项目",()=>{if(!busy)Create();},"plus","dark").Tall(37);
        create.Content=Row(Icon("plus",16,OnFill).Gap(0,0,9),Txt("新建项目",13,OnFill,true),Txt("Ctrl N",11,"Shortcut"));
        create.HorizontalContentAlignment=HorizontalAlignment.Stretch;Nav.Put(create.Gap(1,0,1,tightRail?8:17));
        Button Link(string id,string label,string icon){
            bool on=page==id;string color=on?Wine:"Nav";
            var caption=Txt(label,14,color,on);
            if(id=="devices"){deviceLink=caption;UpdateDeviceCount();}
            var item=Tap(Row(Icon(icon,17,color).Gap(0,0,12),caption),()=>Go(id),on?"ActiveNav":"Transparent").Tall(tightRail?32:36);
            item.Padding=new Thickness(12,0,8,0);item.Margin=new Thickness(0,1,0,1);return item;
        }
        foreach(var (id,key,title) in tabs){
            if(id=="people")Nav.Put(Txt("工程环境",12,Muted,true).Gap(12,20,0,6));
            if(id=="trash"){Footer.Put(Link(id,title+(trash.Count>0?"    "+trash.Count:""),key));continue;}
            Nav.Put(Link(id,title,key));
        }
        if(projects.Count>0){
            Nav.Put(Rule().Gap(10,16,10,11),Txt("项目列表    "+projects.Count,12,Muted,true).Gap(12,1,0,6));
            foreach(var p in projects){
                var key=p.S("id");
                Nav.Put(Row(null,Tap(Txt(p.S("title"),13,key==pid?Wine:Ink,key==pid),()=>Run(async()=>{
                    page="flow";await Refresh(true,key);
                }),"Transparent",null,7).Hint(p.S("title")),Btn("",()=>TrashDialog(projects.First(t=>t.S("id")==key)),"trash-2","bare").Hint("删除项目")));
            }
        }
        if(offered!=null)Footer.Put(UpdateLink().Gap(0,6));
        var status=Tap(Row(Icon("square-terminal",19).Gap(0,0,11),
           V(Txt("本机 Codex",13,Ink,true),Txt(meta.S("cli")==""?"未检测到 CLI":test==null?"●  已检测到 CLI":"●  离线测试",11,meta.S("cli")==""?Wine:Green).Gap(0,3)),
           Icon("settings-2",16,Muted)),Settings,"Transparent",null,10);
        Footer.Put(Rule().Gap(7,8,7,5),status.Hint("显示与运行设置"));
    }
    void Render(){
        if(meta==null)return;
        graph=world=null;recentEvents=null;inspector=null;flowHead=null;
        paintNodes.Clear();paintEdges.Clear();Sidebar();HeaderButtons.Children.Clear();
        string label=tabs.First(t=>t.id==page).label;
        Crumb.Content=H(Icon(tabs.First(t=>t.id==page).icon,16,Muted),Txt(label,13,Muted).Gap(9),page=="flow"&&project!=null?H(Icon("chevron-right",14,Muted).Gap(9,0,9),Txt(project.S("title"),13,Ink,true).Wide(180)):null);
        if(page=="home")HeaderButtons.Put(Btn("接手工程",ImportProject,"folder-open","bare").Gap(0,0,8),Btn("检查交付包",()=>InspectPackage(),"files","rose").Gap(0,0,8),Btn("设置",Settings,"sliders-horizontal","bare"));
        else if(page=="flow"&&project!=null)HeaderButtons.Put(Btn("询问工程师",()=>Discuss(project),"send","rose").Gap(0,0,8),Btn("模型设置",ProjectModels,"settings-2","bare").Hint("项目模型 · "+ModelName(project.S("codex_model"))));
        else if(page!="flow"&&project!=null)HeaderButtons.Put(Btn("回到画布",()=>Go("flow"),"workflow","bare"));
        UIElement main=page switch{
            "home"=>Home(),"templates"=>Templates(),"people"=>People(),"space"=>Space(),"tools"=>Tools(),"devices"=>Devices(),"trash"=>Bin(),
            _ when project==null=>Empty("还没有项目","新建项目后，这里会显示对应的"+label+"。"),
            "flow"=>Flow(),"acceptance"=>AcceptancePage(),"lessons"=>Lessons(),"files"=>Files(),"log"=>History(),"skills"=>Skills(),_=>Home()
        };
        Body.Content=page=="home"||page=="flow"&&project!=null?main:Scroll(Box(main,"Transparent",0).Gap(30,26,30,28));
    }
    void RefreshPage(FrameworkElement content){
        if(Body.Content is ScrollViewer scroll&&scroll.Content is Border holder){
            double y=scroll.VerticalOffset;
            holder.Child=content;scroll.ScrollToVerticalOffset(y);
        }
    }
    void Dialog(string title,UIElement content,string ok="",Action submit=null,double width=620,string key="check",bool danger=false){
        if(busy&&Modal&&Sheet.Child!=null)Sheet.Child.IsEnabled=true;
        hide.Stop();ToastHost.Visibility=Visibility.Collapsed;
        Sheet.Width=width;
        var top=V(Row(null,Txt(title,18,Ink,true),Btn("",Dismiss,"x","bare").Hint("关闭")).Gap(24,13,15,12),Rule());
        var bottom=V(Rule(),Row(null,new Grid(),H(Btn(ok==""?"关闭":"取消",Dismiss,"","bare"),ok==""?null:Btn(ok,submit,key,danger?"danger":"primary").Gap(8))).Gap(22,12,22,12));
        Sheet.Child=Col(top,Scroll(Box(content,"Transparent").Gap(24,15,24,20)),bottom);
        Layout.IsEnabled=false;Shade.Visibility=Visibility.Visible;
        KeyboardNavigation.SetTabNavigation(Shade,KeyboardNavigationMode.Cycle);
        if(content is FrameworkElement form){
            form.Loaded+=(_,_)=>{
                var input=Descendants<TextBox>(form).FirstOrDefault(t=>!t.IsReadOnly&&t.IsVisible);
                if(input!=null&&input.TransformToAncestor(form).Transform(new Point(0,0)).Y<200)input.Focus();
                else {form.Focusable=true;form.Focus();}
            };
        }
    }
    Action restoreDraft;
    void Dismiss(){
        if(restoreDraft!=null){var restore=restoreDraft;restoreDraft=null;restore();return;}
        migrationChoice?.TrySetResult(false);Sheet.Child=null;Shade.Visibility=Visibility.Collapsed;Layout.IsEnabled=true;
    }
    void Info(string title,string body)=>Dialog(title,Input(body,14,200000,true),width:745);
    void Ask(string title,string text,string ok,Action action,bool danger=false)=>Dialog(title,Txt(text,14,Ink,false,true).Gap(0,10,0,12),ok,action,485,danger?"trash-2":"check",danger);
    string Folder(string initial){
        var d=new OpenFolderDialog{Title="选择产品工作区",Multiselect=false};
        if(Directory.Exists(initial))d.InitialDirectory=initial;
        return d.ShowDialog(this)==true?d.FolderName:null;
    }
    string Open(string filter="工程文件|*.*",string dir=null){
        var d=new OpenFileDialog{Filter=filter,CheckFileExists=true};
        if(Directory.Exists(dir))d.InitialDirectory=dir;
        return d.ShowDialog(this)==true?d.FileName:null;
    }
    void ReadDisplay(){
        if(!File.Exists(preferences))return;
        try{
            var opt=JsonNode.Parse(File.ReadAllText(preferences));
            if(opt?["zoom"] is JsonValue z&&z.TryGetValue<double>(out double saved)&&double.IsFinite(saved))
                scale=Math.Clamp(saved,.8,1.2);
            dark=opt.S("theme")=="dark";
            // In older files false meant "automatic". Default to Windows UI fonts.
            yahei=opt.S("font")!="noto";
        }catch(Exception e) when(e is IOException or JsonException or UnauthorizedAccessException or InvalidOperationException){
            scale=1;yahei=true;dark=false;
        }
    }
    void UpdateThemeButton(){
        var label=dark?"浅色":"深色";
        var button=Btn(label,()=>SaveDisplay(!dark,scale,yahei),dark?"sun":"moon","bare").Hint("切换到"+label+"模式");
        button.PreviewMouseLeftButtonDown+=(_,e)=>{
            // Keep the keyboard caret in the active editor on mouse clicks.
            if(Keyboard.FocusedElement is TextBox editor)
                button.Dispatcher.BeginInvoke(()=>{if(editor.IsVisible)editor.Focus();},DispatcherPriority.Input);
        };
        ThemeControl.Content=button;
    }
    void SaveDisplay(bool night,double factor,bool windowsFont){
        try{
            Directory.CreateDirectory(Path.GetDirectoryName(preferences));
            var content=JsonSerializer.Serialize(new{zoom=factor,font=windowsFont?"yahei":"noto",theme=night?"dark":"light"});
            File.WriteAllText(preferences+".tmp",content);
            File.Move(preferences+".tmp",preferences,true);
        }catch(Exception ex) when(ex is IOException or UnauthorizedAccessException){
            Notice("无法保存显示设置。"+ex.Message);return;
        }
        if(dark!=night){
            dark=night;SetPalette(dark);UpdateThemeButton();
        }
        if(yahei!=windowsFont){yahei=windowsFont;FontFamily=yahei?SystemFace:NotoFace;}
        if(scale!=factor){scale=factor;LayoutForSize();}
        if(Modal)Dismiss();
    }
    void Settings(){
        var sizes=Select(new[]{80,90,100,110,120}.Select(x=>(x.ToString(),x+"%")),Math.Round(scale*100).ToString());
        var face=Select([("yahei","微软雅黑 UI（推荐）"),("noto","Noto Sans SC")],yahei?"yahei":"noto");
        var theme=Select([("light","浅色"),("dark","深色")],dark?"dark":"light");
        var models=ModelFields(settings:true);
        var auto=Check("自动检查新版本",File.Exists(AutoMarker));
        var background=BackgroundOption(auto);
        updateInfo=Desc(updateStatus);
        Dialog("显示与运行设置",V(models.Widget.Gap(0,6),Rule().Gap(0,16),Label("外观模式"),theme,Label("界面缩放"),sizes,Desc("100% 使用系统原生比例。小窗口会自动调整布局。"),Label("中文字体"),face,
            CompanionOptions(),Rule().Gap(0,14),H(Mark(36),V(Txt("Rosette  ·  墨玫",16,Ink,true),Desc("Windows 桌面版 "+VersionText+"    /    .NET 10    /    WPF")).Gap(12)).Gap(0,20),
            auto.Gap(0,14),background.Gap(0,9),updateInfo,
            Wrap(Btn("启动向导",Welcome,"compass").Gap(0,10,8),Btn(download!=null||ready!=null||paused?"查看更新":"检查更新",OpenUpdate,"refresh-cw").Gap(0,10,8),Btn("版本历史",Releases,"arrow-up-right").Gap(0,10)),
            Label("执行环境"),Desc(meta.S("cli")+"\n最多并行 3 个任务，每项最长 20 分钟。工程工具仅在你确认后运行。")),
            "保存",()=>{
                if(!models.Valid())return;
                Run(async()=>{
                    if(meta.S("codex_model")!=models.Main.Value||meta.S("effort")!=models.Main.Effort)
                        meta=await engine.Call("default_model",new{codex_model=models.Main.Value,effort=models.Main.Effort});
                    EnableChecks(auto.IsChecked==true,background.IsChecked==true);
                    SaveDisplay(theme.Key()=="dark",int.Parse(sizes.Key())/100.0,face.Key()=="yahei");
                    SaveCompanions(companions with{Strip=showStrip.IsChecked==true,Pet=showPet.IsChecked==true,Quiet=quietPet.IsChecked==true});
                });
            },708);
    }
}
