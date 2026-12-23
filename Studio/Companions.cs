using System.Runtime.InteropServices;
using System.Text.Json;
using System.Windows.Interop;

namespace Rosette;

public partial class Shell {
    string companionFile=>Path.Combine(DataFolder,"companions.json");
    sealed record Place(int X,int Y);
    sealed record CompanionPreferences(bool Strip=false,bool Pet=false,Place StripAt=null,Place PetAt=null,bool Folded=false,bool Quiet=false);
    CompanionPreferences companions=new();
    Companion strip,pet;
    DeskState lastDesk;
    CheckBox showStrip,showPet,quietPet;

    void LoadCompanions(){
        try{
            if(File.Exists(companionFile))
                companions=JsonSerializer.Deserialize<CompanionPreferences>(File.ReadAllText(companionFile))??new();
        }catch(Exception e) when(e is IOException or UnauthorizedAccessException or JsonException){
            Notice("桌面组件设置无法读取，已恢复默认。");
        }
        SyncCompanions();
    }
    void SaveCompanions(CompanionPreferences next){
        try{
            File.WriteAllText(companionFile+".tmp",JsonSerializer.Serialize(next));
            File.Move(companionFile+".tmp",companionFile,true);
        }catch(Exception ex) when(ex is IOException or UnauthorizedAccessException){
            Notice("本次桌面组件设置无法保存。");
        }
        companions=next;
        SyncCompanions();
    }
    void SyncCompanions(){
        void Set(ref Companion window,bool enabled,bool isPet,Place at){
            if(!enabled){window?.Close();window=null;return;}
            if(window!=null)return;
            window=new Companion(this,isPet,test!=null);
            window.ShowAt(at);
        }
        Set(ref strip,companions.Strip,false,companions.StripAt);
        Set(ref pet,companions.Pet,true,companions.PetAt);
        var current=lastDesk??CaptureDesk(project);
        strip?.Refresh(current);
        pet?.Refresh(current);
    }
    void ToggleCompanion(bool isPet,bool enabled){
        var option=isPet?showPet:showStrip;
        if(option!=null)option.IsChecked=enabled;
        SaveCompanions(isPet?companions with{Pet=enabled}:companions with{Strip=enabled});
    }
    void ToggleQuiet(){
        if(quietPet!=null)quietPet.IsChecked=!companions.Quiet;
        SaveCompanions(companions with{Quiet=!companions.Quiet});
    }
    void UpdateCompanions(JsonNode data){
        if(strip==null&&pet==null){lastDesk=null;return;}
        lastDesk=CaptureDesk(data);
        strip?.Refresh(lastDesk);
        pet?.Refresh(lastDesk);
    }
    void OpenMain(){
        if(exiting)return;
        if(WindowState==WindowState.Minimized)SystemCommands.RestoreWindow(this);
        Activate();
        if(!Modal&&!busy)Go(project==null?"home":"flow");
    }
    void DeskCommand(DeskState from,string command,string target=""){
        if(exiting)return;
        if(command=="strip"){ToggleCompanion(false,!companions.Strip);return;}
        if(command=="main"){OpenMain();return;}
        if(Modal||busy||pid!=from.Id||DisplayStage(project)!=from.Key){
            OpenMain();
            if(Modal||busy)Notice("请先完成工作台里的当前操作。");
            return;
        }
        if(command=="resume"&&project.S("interface_help")!=""){OpenMain();ResumeTeam();return;}
        if(command=="stop"||command=="resume"){Act(command);return;}
        OpenMain();
        if(project==null)return;
        if(command=="task"){
            if(nodes.Any(n=>n.S("id")==target))SelectNode(target);
            return;
        }
        if(command=="ask"){Discuss(project);return;}
        switch(from.Key){
            case "clarifying":Clarify();break;
            case "approval":Approve();break;
            case "input":ContinueRepair();break;
            case "build":AttachBuild();break;
            case "budget":case "evidence":Go("acceptance");break;
            case "tool":Go("tools");break;
            case "done":Go("files");break;
            case "ready":case "changes":case "blocked":case "limit":case "failed":Diagnostics(project);break;
        }
    }
    FrameworkElement CompanionOptions(){
        showStrip=Check("项目悬浮窗",companions.Strip);
        showPet=Check("像素桌宠",companions.Pet);
        quietPet=Check("桌宠免打扰",companions.Quiet);
        return V(Label("桌面组件"),Row(null,V(Wrap(showStrip,showPet.Gap(22),quietPet.Gap(22)),
            Desc("拖动调整位置，双击回到画布。单击桌宠查看工作或处理提醒。").Gap(0,8)),
            Companion.Sprite(0,0,1).Gap(12,0,7)));
    }

    // Keep both windows independent of the minimized workbench.
    sealed partial class Companion:Window {
        readonly Shell host;
        readonly bool isPet,testing;
        readonly DispatcherTimer clock=new(){Interval=TimeSpan.FromSeconds(1)};
        DeskState state;
        bool folded,quiet,showingStrip;
        Point? press;
        internal Companion(Shell host,bool isPet,bool testing){
            this.host=host;this.isPet=isPet;this.testing=testing;
            Title=isPet?"墨玫 · 桌宠":"墨玫 · 悬浮窗";
            Topmost=!testing;ShowInTaskbar=false;ShowActivated=false;WindowStyle=WindowStyle.None;
            ResizeMode=ResizeMode.NoResize;AllowsTransparency=true;Background=Brushes.Transparent;
            WindowStartupLocation=WindowStartupLocation.Manual;
            FontFamily=host.FontFamily;SnapsToDevicePixels=true;UseLayoutRounding=true;
            TextOptions.SetTextFormattingMode(this,TextFormattingMode.Display);
            if(isPet)InitPet();
            else{
                Width=388;SizeToContent=SizeToContent.Height;
                SizeChanged+=(_,_)=>{
                    if(!testing&&IsVisible)Dispatcher.BeginInvoke(()=>{if(IsVisible)Clamp(null,false);},DispatcherPriority.Loaded);
                };
            }
            Refresh(host.lastDesk??host.CaptureDesk(host.project));
            clock.Tick+=(_,_)=>Tick();
            if(!testing)clock.Start();
            MouseLeftButtonDown+=(_,e)=>{
                if(e.ClickCount==2){e.Handled=true;press=null;RunCommand("main");return;}
                press=e.GetPosition(this);CaptureMouse();
            };
            MouseMove+=(_,e)=>{
                if(press is not Point start||e.LeftButton!=MouseButtonState.Pressed)return;
                var delta=e.GetPosition(this)-start;
                if(Math.Abs(delta.X)<SystemParameters.MinimumHorizontalDragDistance&&
                   Math.Abs(delta.Y)<SystemParameters.MinimumVerticalDragDistance)return;
                press=null;ReleaseMouseCapture();CloseBubble();
                if(Mouse.LeftButton!=MouseButtonState.Pressed)return;
                DragMove();
                if(IsVisible&&!testing){
                    Clamp(null,false,true);
                    if(GetWindowRect(Handle,out var bounds)){
                        var pos=new Place(bounds.Left,bounds.Top);
                        host.SaveCompanions(isPet?host.companions with{PetAt=pos}:host.companions with{StripAt=pos});
                    }
                }
            };
            LostMouseCapture+=(_,_)=>press=null;
            MouseLeftButtonUp+=(_,e)=>{
                if(press==null)return;
                press=null;ReleaseMouseCapture();
                if(isPet)PetClick();
            };
            PreviewKeyDown+=(_,e)=>{
                if(e.Key==Key.Escape&&BubbleOpen){CloseBubble();e.Handled=true;}
                else if(e.Key==Key.Escape||e.SystemKey==Key.F4&&Keyboard.Modifiers.HasFlag(ModifierKeys.Alt)){
                    e.Handled=true;HideWidget();
                }else if(isPet&&e.Key is Key.Enter or Key.Space){e.Handled=true;PetClick();}
            };
            if(!testing)Microsoft.Win32.SystemEvents.DisplaySettingsChanged+=ScreensChanged;
            Closed+=(_,_)=>{
                clock.Stop();animation.Stop();CloseBubble();
                if(!testing)Microsoft.Win32.SystemEvents.DisplaySettingsChanged-=ScreensChanged;
            };
        }
        void HideWidget()=>host.ToggleCompanion(isPet,false);
        void Fold()=>host.SaveCompanions(host.companions with{Folded=!folded});
        void RunCommand(string command,string target=""){
            CloseBubble();
            host.DeskCommand(state,command,target);
        }
        void UpdateMenu(){
            var menu=new ContextMenu();
            void Item(string text,Action action){
                var item=new MenuItem{Header=text};
                item.Click+=(_,_)=>action();
                menu.Items.Add(item);
            }
            Item("打开墨玫",()=>RunCommand("main"));
            if(state.Id!="")Item("询问工程师",()=>RunCommand("ask"));
            if(isPet){
                Item(showingStrip?"隐藏悬浮窗":"显示悬浮窗",()=>RunCommand("strip"));
                Item(quiet?"恢复提醒":"免打扰",host.ToggleQuiet);
            }else Item(folded?"展开详情":"收起详情",Fold);
            menu.Items.Add(new Separator());
            Item(isPet?"隐藏桌宠":"隐藏悬浮窗",HideWidget);
            ContextMenu=menu;
        }
        void ScreensChanged(object sender,EventArgs args)=>Dispatcher.BeginInvoke(()=>{
            CloseBubble();if(IsVisible)Clamp(null,false);
        });
        public void Refresh(DeskState next){
            FontFamily=host.FontFamily;
            var prefs=host.companions;
            var before=state;
            if(before!=null&&folded==prefs.Folded&&quiet==prefs.Quiet&&showingStrip==prefs.Strip&&
               (before with{Active=next.Active})==next&&before.Active.SequenceEqual(next.Active))return;
            if(next.Id!=before?.Id)detailsOpen=false;
            state=next;
            folded=prefs.Folded;quiet=prefs.Quiet;showingStrip=prefs.Strip;
            UpdateMenu();
            if(isPet)RefreshPet(before);
            else RenderPanel();
        }
        // Persist physical desktop coordinates. A saved position can be on another DPI or a removed monitor.
        [StructLayout(LayoutKind.Sequential)]
        struct Bounds {public int Left,Top,Right,Bottom;}
        [StructLayout(LayoutKind.Sequential)]
        struct Monitor {public int Size;public Bounds Screen,Work;public int Flags;}
        [DllImport("user32.dll")]static extern IntPtr MonitorFromRect(ref Bounds rect,uint flags);
        [DllImport("user32.dll")]static extern bool GetMonitorInfoW(IntPtr monitor,ref Monitor info);
        [DllImport("user32.dll")]static extern bool GetWindowRect(IntPtr handle,out Bounds rect);
        [DllImport("user32.dll")]static extern bool SetWindowPos(IntPtr hwnd,IntPtr after,int x,int y,int w,int h,uint flags);
        IntPtr Handle=>new WindowInteropHelper(this).Handle;
        int? bottomGap;
        internal static (int x,int y) Fit(int x,int y,int w,int h,int left,int top,int right,int bottom)=>
            (Math.Clamp(x,left,Math.Max(left,right-w)),Math.Clamp(y,top,Math.Max(top,bottom-h)));
        void Clamp(Place at,bool initial,bool dragged=false){
            if(!GetWindowRect(Handle,out var b))return;
            int w=b.Right-b.Left,h=b.Bottom-b.Top;
            if(at!=null)b=new Bounds{Left=at.X,Top=at.Y,Right=at.X+w,Bottom=at.Y+h};
            var m=new Monitor{Size=Marshal.SizeOf<Monitor>()};
            if(!GetMonitorInfoW(MonitorFromRect(ref b,2),ref m))return;
            var a=m.Work;
            int x=initial&&at==null?a.Right-w-24:b.Left;
            int y=initial&&at==null?a.Bottom-h-24:b.Top;
            if(!isPet){
                if(initial||dragged)bottomGap=y+h>=a.Bottom-52?Math.Clamp(a.Bottom-y-h,0,52):null;
                if(bottomGap is int gap)y=a.Bottom-h-gap;
                MaxHeight=Math.Max(120,(a.Bottom-a.Top)/VisualTreeHelper.GetDpi(this).DpiScaleY);
            }
            (x,y)=Fit(x,y,w,h,a.Left,a.Top,a.Right,a.Bottom);
            if(!dragged&&isPet&&host.strip!=null&&GetWindowRect(host.strip.Handle,out var panel)){
                var area=new Rect(a.Left,a.Top,a.Right-a.Left,a.Bottom-a.Top);
                var spot=AvoidPanel(new Rect(x,y,w,h),new Rect(panel.Left,panel.Top,panel.Right-panel.Left,panel.Bottom-panel.Top),area);
                x=(int)spot.X;y=(int)spot.Y;
            }
            if(isPet&&BubbleOpen&&GetWindowRect(Handle,out var was)&&(x!=was.Left||y!=was.Top))CloseBubble();
            SetWindowPos(Handle,IntPtr.Zero,x,y,0,0,0x15);
            if(!isPet&&!dragged&&host.pet is {IsVisible:true,press:null} pet)pet.Clamp(null,false);
        }
        internal static Rect AvoidPanel(Rect pet,Rect panel,Rect area){
            if(!pet.IntersectsWith(panel))return pet;
            foreach(var point in new Point[]{new(panel.Left-pet.Width-16,pet.Y),new(panel.Right+16,pet.Y),
                                            new(pet.X,panel.Top-pet.Height-12),new(pet.X,panel.Bottom+12)}){
                var next=new Rect(point,pet.Size);
                if(area.Contains(next))return next;
            }
            return pet;
        }
        public void ShowAt(Place at){
            Left=testing?-4600:SystemParameters.WorkArea.Right-Width-24;
            Top=testing?-3400:SystemParameters.WorkArea.Bottom-(isPet?Height:330)-24;
            if(!testing)SourceInitialized+=(_,_)=>Clamp(at,true);
            Show();
            if(!testing)Dispatcher.BeginInvoke(()=>{if(IsVisible)Clamp(at,true);},DispatcherPriority.Loaded);
        }
    }
}
