using System.Runtime.InteropServices;
using System.Text.Json;
using System.Windows.Interop;
using System.Windows.Media.Imaging;

namespace Rosette;

public partial class Shell {
    string companionFile=>Path.Combine(DataFolder,"companions.json");
    sealed record Place(int X,int Y);
    sealed record CompanionPreferences(bool Strip=false,bool Pet=false,Place StripAt=null,Place PetAt=null);
    CompanionPreferences companions=new();
    Companion strip,pet;
    CheckBox showStrip,showPet;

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
            window=new Companion(isPet,test!=null,OpenMain,()=>{
                if(isPet){if(showPet!=null)showPet.IsChecked=false;SaveCompanions(companions with{Pet=false});}
                else{if(showStrip!=null)showStrip.IsChecked=false;SaveCompanions(companions with{Strip=false});}
            },pos=>SaveCompanions(isPet?companions with{PetAt=pos}:companions with{StripAt=pos}));
            window.ShowAt(at);
        }
        Set(ref strip,companions.Strip,false,companions.StripAt);
        Set(ref pet,companions.Pet,true,companions.PetAt);
        UpdateCompanions(project);
    }
    void UpdateCompanions(JsonNode data){
        if(strip==null&&pet==null)return;
        var title=data==null?"Rosette":data.S("title");
        var key=data.S("status");
        var tasks=data.A("nodes");
        key=DisplayStage(data);
        var status=data==null?"待机":State(key);
        var progress=key=="working"&&tasks.Count>0?$"{tasks.Count(n=>n.S("state")=="done")}/{tasks.Count}":
            data.S("status")=="working"&&data["repair"].I("round")>0?$"第 {data["repair"].I("round")} 轮":"";
        strip?.Refresh(title,key,status,progress);
        pet?.Refresh(title,key,status,progress);
    }
    void OpenMain(){
        if(exiting)return;
        if(WindowState==WindowState.Minimized)SystemCommands.RestoreWindow(this);
        Activate();
        if(!Modal&&!busy&&project!=null)Go("flow");
    }
    FrameworkElement CompanionOptions(){
        showStrip=Check("项目悬浮窗",companions.Strip);
        showPet=Check("像素桌宠",companions.Pet);
        return V(Label("桌面组件"),Row(null,V(H(showStrip,showPet.Gap(26)),
            Desc("保存后置顶显示，可单独拖动。双击回到工作台，右键隐藏。").Gap(0,8)),
            Companion.Sprite(0,0,1).Gap(12,0,7)));
    }

    // These windows have no Owner, so minimizing the workbench keeps them visible.
    sealed class Companion:Window {
        readonly bool isPet,testing;
        readonly Action<Place> moved;
        readonly TextBlock titleText,statusText,countText;
        readonly Image avatar;
        readonly DispatcherTimer animation=new(){Interval=TimeSpan.FromMilliseconds(180)};
        static readonly Lazy<BitmapImage> Sheet=new(()=>new BitmapImage(new Uri("pack://application:,,,/Pet.png")));
        static readonly BitmapSource[,] Frames=new BitmapSource[5,4];
        int row,ticks;
        static BitmapSource Frame(int state,int frame){
            if(Frames[state,frame]==null){
                var source=new CroppedBitmap(Sheet.Value,new Int32Rect(56*frame,64*state,56,64));
                source.Freeze();Frames[state,frame]=source;
            }
            return Frames[state,frame];
        }
        internal static Image Sprite(int state,int frame,double size){
            var img=new Image{Source=Frame(state,frame),Width=56*size,Height=64*size,SnapsToDevicePixels=true};
            RenderOptions.SetBitmapScalingMode(img,BitmapScalingMode.NearestNeighbor);
            return img;
        }
        internal Companion(bool isPet,bool testing,Action open,Action hide,Action<Place> moved){
            this.isPet=isPet;this.testing=testing;this.moved=moved;
            Title=isPet?"墨玫 · 桌宠":"墨玫 · 悬浮窗";
            Topmost=!testing;ShowInTaskbar=false;ShowActivated=false;WindowStyle=WindowStyle.None;
            ResizeMode=ResizeMode.NoResize;AllowsTransparency=true;Background=Brushes.Transparent;
            WindowStartupLocation=WindowStartupLocation.Manual;
            FontFamily=SystemFace;SnapsToDevicePixels=true;UseLayoutRounding=true;
            TextOptions.SetTextFormattingMode(this,TextFormattingMode.Display);
            Cursor=Cursors.Hand;
            if(isPet){
                Width=112;Height=128;
                Content=avatar=Sprite(0,0,2);
                animation.Tick+=(_,_)=>{
                    int step=++ticks%28;
                    int frame=step==17?1:row==1?(step/2%2==0?0:2):step is 4 or 5 or 6?2:step is 21 or 22?3:0;
                    avatar.Source=Frame(row,frame);
                };
                if(!testing&&SystemParameters.ClientAreaAnimation)animation.Start();
            }else{
                Width=302;Height=46;
                titleText=Txt("",13,Ink,true);
                statusText=Txt("",12,Wine,true);
                countText=Txt("",12,Muted);
                var line=Row(Mark(23).Mid().Gap(12,0,9),titleText,
                    H(statusText.Gap(8),countText.Gap(9),Btn("",hide,"x","bare").Hint("隐藏悬浮窗").Gap(3,0,3)));
                Content=Box(line,Card,0,22,"Outline");
            }
            var menu=new ContextMenu();
            var activate=new MenuItem{Header="打开墨玫"};
            activate.Click+=(_,_)=>open();
            var dismiss=new MenuItem{Header=isPet?"隐藏桌宠":"隐藏悬浮窗"};
            dismiss.Click+=(_,_)=>hide();
            menu.Items.Add(activate);menu.Items.Add(dismiss);ContextMenu=menu;
            MouseLeftButtonDown+=(_,e)=>{
                if(e.ClickCount==2){open();return;}
                if(e.LeftButton!=MouseButtonState.Pressed)return;
                DragMove();
                if(IsVisible&&!testing){Clamp(null,false);if(GetWindowRect(Handle,out var bounds))moved(new Place(bounds.Left,bounds.Top));}
            };
            PreviewKeyDown+=(_,e)=>{
                if(e.Key==Key.Escape||e.SystemKey==Key.F4&&Keyboard.Modifiers.HasFlag(ModifierKeys.Alt)){e.Handled=true;hide();}
            };
            if(!testing)Microsoft.Win32.SystemEvents.DisplaySettingsChanged+=ScreensChanged;
            Closed+=(_,_)=>{
                animation.Stop();
                if(!testing)Microsoft.Win32.SystemEvents.DisplaySettingsChanged-=ScreensChanged;
            };
        }
        void ScreensChanged(object sender,EventArgs args)=>Dispatcher.BeginInvoke(()=>{if(IsVisible)Clamp(null,false);});
        public void Refresh(string title,string key,string status,string count){
            ToolTip=$"{title}  ·  {status}  {count}\n双击打开工作台，右键隐藏";
            row=key switch{
                "working" or "planning" or "stopping" or "assigning" or "optimizing" or "repairing" or "checking" or "coordinating" or "simulating" or "building" or "rechecking"=>1,
                "approval" or "clarifying" or "ready" or "input" or "build" or "limit" or "tool"=>2,
                "done"=>3,"failed" or "changes" or "blocked"=>4,_=>0};
            if(isPet){avatar.Source=Frame(row,0);return;}
            titleText.Text=title;statusText.Text=status;countText.Text=count;
            statusText.Foreground=C(row==3?Green:row==4?"Danger":Wine);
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
        void Clamp(Place at,bool initial){
            if(!GetWindowRect(Handle,out var b))return;
            int w=b.Right-b.Left,h=b.Bottom-b.Top;
            if(at!=null)b=new Bounds{Left=at.X,Top=at.Y,Right=at.X+w,Bottom=at.Y+h};
            var m=new Monitor{Size=Marshal.SizeOf<Monitor>()};
            if(!GetMonitorInfoW(MonitorFromRect(ref b,2),ref m))return;
            var a=m.Work;
            int x=initial&&at==null?a.Right-w-24:b.Left;
            int y=initial&&at==null?a.Bottom-h-(isPet?94:24):b.Top;
            x=Math.Clamp(x,a.Left,Math.Max(a.Left,a.Right-w));
            y=Math.Clamp(y,a.Top,Math.Max(a.Top,a.Bottom-h));
            SetWindowPos(Handle,IntPtr.Zero,x,y,0,0,0x15);
        }
        public void ShowAt(Place at){
            Left=testing?-4600:SystemParameters.WorkArea.Right-Width-24;
            Top=testing?-3400:SystemParameters.WorkArea.Bottom-Height-(isPet?94:24);
            if(!testing)SourceInitialized+=(_,_)=>Clamp(at,true);
            Show();
            if(!testing)Dispatcher.BeginInvoke(()=>{if(IsVisible)Clamp(at,true);},DispatcherPriority.Loaded);
        }
    }
}
