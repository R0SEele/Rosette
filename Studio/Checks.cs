using System.Windows.Media.Imaging;
using System.IO.Compression;

namespace Rosette;
public partial class Shell {
    void Fail(Exception e){
        File.WriteAllText(Path.Combine(test,"error.txt"),e.ToString());Close();
    }
    static void Expect(bool ok,string reason){if(!ok)throw new Exception(reason);}
    async Task Snap(string name){
        await Dispatcher.InvokeAsync(UpdateLayout,DispatcherPriority.ApplicationIdle);
        await Task.Delay(65);
        UpdateLayout();
        var dpi=VisualTreeHelper.GetDpi(this);
        var bmp=new RenderTargetBitmap((int)Math.Round(ActualWidth*dpi.DpiScaleX),(int)Math.Round(ActualHeight*dpi.DpiScaleY),
            dpi.PixelsPerInchX,dpi.PixelsPerInchY,PixelFormats.Pbgra32);
        bmp.Render(Surface);
        var enc=new PngBitmapEncoder();enc.Frames.Add(BitmapFrame.Create(bmp));
        using var file=File.Create(Path.Combine(test,name+".png"));enc.Save(file);
    }
    async Task ClickTest(string label){
        UpdateLayout();
        var b=Descendants<Button>(Sheet).First(b=>Descendants<TextBlock>(b).Any(t=>t.Text==label));
        Expect(b.IsEnabled,"Button disabled "+label);
        b.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        await IdleTest();
    }
    async Task IdleTest(){
        for(int i=0;busy&&i<300;i++)await Task.Delay(50);
        Expect(!busy&&!File.Exists(Path.Combine(test,"ui-errors.txt")),"Action failed: "+Message.Text);
    }
    void ToggleTheme(){
        ((Button)ThemeControl.Content).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    }
    async Task AwaitState(string value){
        for(int i=0;i<120;i++){
            await Refresh(false);
            if(project.S("status")==value)return;
            if(project.S("status")=="failed")throw new Exception(project.A("events").ToJsonString());
            await Task.Delay(110);
        }
        throw new TimeoutException(value+" "+project?.ToJsonString());
    }
    async Task Test(){
        Expect(test!=null&&projects.Count==0&&trash.Count==0,"expected isolated database");
        foreach(var path in Glyphs.Paths.Values)Geometry.Parse(path);
        var queue=JsonNode.Parse("""[{"id":"a","limit":3,"status":"working","nodes":[{"id":"1","state":"pending"},{"id":"2","state":"pending"},{"id":"3","state":"pending"}]},{"id":"b","limit":2,"status":"working","nodes":[{"id":"4","state":"pending"},{"id":"5","state":"pending","depends":["4"]}]}]""").AsArray();
        Expect(Scheduler.Select(queue,0).Select(x=>x.task).SequenceEqual(["1","4","2"]),"rotation or dependency failure");
        queue[0]["limit"]=1;
        Expect(Scheduler.Select(queue,1).Select(x=>x.task).SequenceEqual(["4","1"]),"project concurrency failure");
        Expect(ParseRelease(JsonNode.Parse("""{"tag_name":"v1.1"}"""))==null,"same version offered");
        var release=JsonNode.Parse("""{"tag_name":"v1.2","assets":[{"name":"Rosette-Setup.exe","size":101}]}""");
        release["assets"][0]["browser_download_url"]=Repo+"/releases/download/v1.2/Rosette-Setup.exe";
        try{ParseRelease(release);throw new Exception("missing digest accepted");}catch(InvalidDataException){}
        release["assets"][0]["digest"]="sha256:"+new string('a',64);
        Expect(ParseRelease(release).Size==101,"release not detected");
        var migrated=Path.Combine(test,"migrated");
        var old=Path.Combine(test,"old");
        Directory.CreateDirectory(old);
        File.Copy(Path.Combine(DataFolder,"Rosette.sqlite3"),Path.Combine(old,"Rosette.sqlite3"));
        CopyLegacy(old,migrated);
        Expect(File.Exists(Path.Combine(migrated,"Rosette.sqlite3")),"migration failed");
        try{CopyLegacy(DataFolder,migrated);throw new Exception("overwrote existing data");}catch(IOException){}
        var first=ChooseMigration();
        await Snap("migration");
        await ClickTest("全新使用");Expect(await first,"startup choice lost");
        Welcome();await Snap("welcome");await ClickTest("完成设置");
        Go("templates");EditTemplate("","评审纪要","# {{项目名称}}\\n\\n{{实现路线}}");
        await ClickTest("保存模板");ToastHost.Visibility=Visibility.Collapsed;await Snap("templates");
        Expect(meta.Map("templates").Count()==5,"template not saved");Go("home");
        await Snap("home");
        var editor=goalBox;
        editor.Text="保留输入";editor.CaretIndex=2;
        ToggleTheme();
        Expect(dark&&editor==goalBox&&goalBox.Text=="保留输入"&&goalBox.CaretIndex==2,"theme lost editor");
        Expect(JsonNode.Parse(File.ReadAllText(preferences)).S("theme")=="dark","theme not saved");
        editor.Text="";
        await Snap("home-dark");
        Settings();await Snap("settings-dark");
        var prefs=Descendants<ComboBox>(Sheet).ToArray();
        Expect(prefs[0].Key()=="dark"&&prefs[1].Key()=="100","settings do not reflect active theme");
        prefs[0].SelectedIndex=0;await ClickTest("保存");
        Expect(!dark&&editor==goalBox,"theme failed to restore");
        SaveDisplay(true,1.1,false);
        dark=false;scale=1;yahei=true;ReadDisplay();
        Expect(dark&&scale==1.1&&!yahei,"saved display preferences not read");
        SaveDisplay(false,1,true);
        Width=950;Height=615;await Snap("small");
        Create("fpga");await Snap("compact");
        var compactOptions=Descendants<ComboBox>(Sheet).ToArray();
        Expect(compactOptions[0].Key()=="fpga"&&compactOptions[1].Items.OfType<ComboBoxItem>().All(i=>(string)i.Tag!="stm32"),"FPGA family list");
        compactOptions[0].SelectedIndex=1;UpdateLayout();
        Expect(Descendants<ComboBox>(Sheet).Skip(1).First().Items.OfType<ComboBoxItem>().Any(i=>(string)i.Tag=="stm32"),"MCU family list");
        Dismiss();
        Width=1216;Height=800;
        string dir=Path.Combine(test,"product");Directory.CreateDirectory(dir);
        draftRoot=dir;idea="开发一套数据采集系统，完成采集板、固件、上位机与验证工具。";
        Create("circuit");await ClickTest("添加模块");UpdateLayout();
        var options=Descendants<ComboBox>(Sheet).ToList();
        Expect(options[3].Key()=="apps","additional module");
        options[3].SelectedIndex=1;UpdateLayout();
        var families=Descendants<ComboBox>(Sheet).Skip(4).First();
        families.SelectedIndex=1;Expect(families.Key()=="stm32","incorrect module");
        await ClickTest("添加模块");UpdateLayout();
        var boxes=Descendants<TextBox>(Sheet).ToArray();boxes[0].Text="多通道采集系统";
        var route=Descendants<ComboBox>(Sheet).ElementAt(5);
        route.SelectedIndex=2;
        Expect(Descendants<TextBox>(Sheet).Any(x=>x.Text=="FreeRTOS"),"route picker");
        ToastHost.Visibility=Visibility.Collapsed;await Snap("create");
        SetPalette(true);await Snap("create-dark");SetPalette(false);
        await ClickTest("开始规划");
        await AwaitState("approval");
        Expect(project.A("modules").Count==3,"modules not saved");
        Expect(nodes.Count==6&&nodes.Skip(1).All(n=>n.S("state")=="pending"),"unexpected work before confirmation");
        await Snap("flow");
        var originalWorld=world;
        var originalNode=world.Children.OfType<Button>().First();
        for(int i=0;i<60;i++){
            pan=new Vector(i,2*i);PlaceGraph();
        }
        ZoomBy(1.25);
        var transform=world.RenderTransform.Value;
        ToggleTheme();
        Expect(world==originalWorld&&world.RenderTransform.Value==transform&&originalNode==world.Children.OfType<Button>().First(),"panning recreated nodes");
        pan=new Vector();zoom=1;PlaceGraph();SelectNode("T2");
        await Snap("flow-dark");
        int changes=0;
        var prior=project;
        for(int i=0;i<50;i++){
            project=prior.DeepClone();
            project["events"][0]["msg"]="progress "+i;
            UpdateFlow(prior);
            if(world!=originalWorld||originalNode!=world.Children.OfType<Button>().First())changes++;
        }
        Expect(changes==0&&eventMessage.Text=="progress 49","log update replaced graph");
        project=prior;UpdateFlow(null);ToggleTheme();
        DeleteNode(workers.ElementAt(1));await Snap("remove");
        await ClickTest("删除 2 个任务");
        Expect(nodes.Count==4,"remove task");Act("undo_remove");await IdleTest();
        Expect(nodes.Count==6,"undo");
        Go("skills");await skillLoading;await Snap("skills");ToggleTheme();await Snap("skills-dark");ToggleTheme();
        Go("flow");Approve();await IdleTest();await Snap("confirm");await ClickTest("确认派工");
        var runGraph=world;
        await AwaitState("ready");
        Expect(world==runGraph,"background update recreated graph");
        Expect(nodes.All(n=>n.S("state")=="done"&&n.I("attempt")==1),"task loss or duplicate");
        Expect(project.Map("skill_installed").Count()>=4,"missing skill assignments");
        Go("skills");await skillLoading;await Snap("installed");Go("flow");
        Expect(File.Exists(Path.Combine(project.S("delivery"),".rosette-report.json")),"no report");
        selected="review";Render();await Snap("ready");
        Act("revise","T2","检查采集异常");await IdleTest();await AwaitState("ready");
        Expect(nodes[1].I("attempt")==1&&nodes[2].I("attempt")==2&&nodes[3].I("attempt")==1&&nodes[4].I("attempt")==2&&nodes[5].I("attempt")==2,"revision scope");
        Go("lessons");
        Lesson(project.A("incidents").Single());UpdateLayout();
        Descendants<TextBox>(Sheet).Single().Text="核对采样异常时的缓冲区处理。";
        await ClickTest("保存经验");ToastHost.Visibility=Visibility.Collapsed;await Snap("lessons");
        Expect(project.A("incidents")[0].S("rule")!="","lesson not kept");
        Go("flow");Act("accept");await IdleTest();
        Expect(project.S("status")=="done","accept");
        Overview();await ClickTest("复制项目配置");UpdateLayout();
        Expect(Descendants<TextBox>(Sheet).Any(t=>t.Text==project.S("goal")),"clone goal");
        Dismiss();
        var zip=Path.Combine(test,"test.zip");
        await engine.Call("export",new{id=pid,native=zip});
        using(var data=ZipFile.OpenRead(zip))Expect(data.Entries.Count==5,"incomplete ZIP");
        await DevicesUpdate(false);
        foreach(var id in new[]{"files","log","people","tools","space","devices"}){
            Go(id);await Snap(id);
            if(id=="tools"||id=="space"||id=="devices"){
                var scroll=(ScrollViewer)Body.Content;
                if(id=="tools"){scroll.ScrollToVerticalOffset(140);UpdateLayout();}
                var pos=scroll.VerticalOffset;
                ToggleTheme();UpdateLayout();
                Expect(Body.Content==scroll&&scroll.VerticalOffset==pos,"theme reset scroll offset");
                if(id=="tools"){Expect(pos>0,"scroll check did not move");scroll.ScrollToTop();}
                await Snap(id+"-dark");ToggleTheme();
            }
        }
        Go("flow");TrashDialog(project);await ClickTest("移至回收站");Go("trash");await Snap("trash");
        Expect(trash.Count==1&&projects.Count==0,"trash");
        Act("restore",item:trash[0]);await IdleTest();Expect(project!=null&&trash.Count==0,"restore");
        Act("trash");await IdleTest();Act("purge",item:trash[0]);await IdleTest();
        Expect(trash.Count==0&&projects.Count==0&&Directory.Exists(Path.Combine(dir,"Deliveries")),"purge");
        Go("home");idea="想做一台便携式采集仪";Create("mcu");
        await ClickTest("开始规划");await AwaitState("clarifying");
        Expect(nodes.Count==1,"premature dispatch");
        Clarify();await Snap("clarify");
        await ClickTest("FreeRTOS");
        Descendants<TextBox>(Sheet).Last().Text="1 kHz，误差低于 1%。";
        await ClickTest("提交答复");await AwaitState("approval");
        Expect(project.A("decisions").Count==2&&nodes.Skip(1).All(n=>n.I("attempt")==0),"answer or approval lost");
        Overview();await Snap("decisions");Dismiss();
        File.WriteAllText(Path.Combine(test,"passed.txt"),"Migration, updates, welcome, templates, lessons, clarification, routes, WPF, themes, preferences, editor, scroll, graph reuse, scheduler, skills, approval, handoffs, review, revision, export, restore, purge OK");
        Close();
    }
}
