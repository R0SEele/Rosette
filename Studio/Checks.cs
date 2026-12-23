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
    void CompanionShot(string name,Companion window){
        window.UpdateLayout();
        var bmp=new RenderTargetBitmap((int)Math.Ceiling(window.ActualWidth*2),(int)Math.Ceiling(window.ActualHeight*2),192,192,PixelFormats.Pbgra32);
        bmp.Render((Visual)window.Content);
        var encoder=new PngBitmapEncoder();encoder.Frames.Add(BitmapFrame.Create(bmp));
        using var file=File.Create(Path.Combine(test,name+".png"));encoder.Save(file);
    }
    void SpeechShot(string name){
        var view=pet.BubbleView;
        Expect(pet.BubbleOpen&&view!=null,"missing desktop reminder");
        Expect(PresentationSource.FromVisual(view)!=null,"native popup is not visible");
        view.Measure(new Size(300,500));
        view.Arrange(new Rect(view.DesiredSize));
        view.UpdateLayout();
        var bmp=new RenderTargetBitmap((int)Math.Ceiling(view.ActualWidth*2),(int)Math.Ceiling(view.ActualHeight*2),192,192,PixelFormats.Pbgra32);
        bmp.Render(view);
        var encoder=new PngBitmapEncoder();encoder.Frames.Add(BitmapFrame.Create(bmp));
        using var file=File.Create(Path.Combine(test,name+".png"));encoder.Save(file);
    }
    static void DeskClick(FrameworkElement root,string caption){
        root.UpdateLayout();
        var button=Descendants<Button>(root).FirstOrDefault(b=>b.Tag as string==caption||b.ToolTip as string==caption||
            Descendants<TextBlock>(b).Any(t=>t.Text==caption));
        Expect(button!=null&&button.IsEnabled,"missing desktop button: "+caption);
        button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    }
    async Task TestDesk(){
        Expect(Companion.Fit(2900,1350,388,400,-1920,0,0,1080)==(-388,680),"monitor removal");
        Expect(Companion.Fit(-2500,-800,388,140,-1920,-200,0,800)==(-1920,-200),"left monitor");
        var panel=new Rect(1450,520,388,420);
        Expect(!Companion.AvoidPanel(new Rect(1700,795,112,128),panel,new Rect(0,0,1920,1080)).IntersectsWith(panel),"old pet position overlaps panel");
        Expect(pet.BubbleOpen&&CaptureDesk(project).Percent==0,"approval alert missing");
        SpeechShot("speech-approval");
        DeskClick(pet.BubbleView,"关闭气泡");
        UpdateCompanions(project.DeepClone());
        Expect(!pet.BubbleOpen,"poll repeated a dismissed alert");
        pet.PetClick();SpeechShot("speech-quiet");DeskClick(pet.BubbleView,"免打扰");
        Expect(companions.Quiet,"quiet action failed");
        pet.PetClick();
        var sample=project.DeepClone();
        sample["status"]="working";sample["stage"]="working";
        sample["token_usage"]=JsonNode.Parse("""{"input_tokens":16240,"output_tokens":2596,"cached_input_tokens":10800,"cached_input_tokens_reports":3,"turns":3}""");
        var tasks=sample.A("nodes");
        tasks[1]["state"]="done";
        tasks[2]["title"]="实现多通道同步采样";
        tasks[3]["title"]="开发实时波形监视器";
        for(int i=2;i<=3;i++){
            tasks[i]["state"]="active";
            tasks[i]["started"]=DateTimeOffset.UtcNow.ToUnixTimeMilliseconds()-(i==2?156000:89000);
        }
        var state=CaptureDesk(sample);
        Expect(state.Percent==29&&state.Active.Length==2&&state.Tokens==18836.ToString("N0"),"wrong dashboard totals");
        UpdateCompanions(sample);
        CompanionShot("strip-work",strip);CompanionShot("pet-work",pet);
        var visual=strip.Content;
        UpdateCompanions(sample.DeepClone());
        Expect(ReferenceEquals(strip.Content,visual),"identical poll recreated desktop UI");
        pet.PetClick();SpeechShot("speech-work");
        SetPalette(true);CompanionShot("strip-work-dark",strip);SpeechShot("speech-work-dark");SetPalette(false);
        DeskClick(strip,"用量明细");CompanionShot("strip-tokens",strip);
        DeskClick(strip,"用量明细");
        pet.PetClick();
        Expect(!pet.BubbleOpen,"manual bubble remained open");
        sample["title"]=new string('工',52);
        tasks[4]["state"]="active";tasks[4]["title"]=new string('测',60);
        UpdateCompanions(sample);CompanionShot("strip-long",strip);
        Expect(strip.ActualWidth<=390&&strip.ActualHeight<510,"long task overflow");
        sample["status"]="paused";
        foreach(var t in tasks.Where(n=>n.S("state")=="active"))t["state"]="pending";
        UpdateCompanions(sample);CompanionShot("pet-sleep",pet);
        sample["status"]="working";sample["stage"]="checking";
        UpdateCompanions(sample);CompanionShot("pet-check",pet);
        sample["stage"]="working";sample["status"]="working";tasks[2]["state"]="active";tasks[3]["state"]="active";
        sample["title"]=project.S("title");
        UpdateCompanions(sample);
        DeskClick(strip,"收起详情");CompanionShot("strip-mini",strip);DeskClick(strip,"展开详情");
        tasks[4]["title"]="验证数据链路";
        for(int i=2;i<=4;i++)tasks[i]["state"]="done";
        tasks[5]["state"]="active";tasks[5]["started"]=DateTimeOffset.UtcNow.ToUnixTimeMilliseconds()-34000;
        sample["stage"]="checking";
        sample["token_usage"]=JsonNode.Parse("""{"input_tokens":27654,"output_tokens":4846,"turns":5}""");
        UpdateCompanions(sample);CompanionShot("sample-check",strip);
        tasks[5]["state"]="done";sample["status"]="ready";sample["quality"]["can_accept"]=true;
        sample["token_usage"]=JsonNode.Parse("""{"input_tokens":35452,"output_tokens":5918,"turns":6}""");
        UpdateCompanions(sample);CompanionShot("sample-ready",strip);
        sample["status"]="done";UpdateCompanions(sample);CompanionShot("sample-done",strip);
        tasks[2]["state"]="pending";tasks[3]["state"]="pending";tasks[4]["state"]="pending";tasks[5]["state"]="pending";
        sample["status"]="failed";tasks[2]["state"]="failed";
        UpdateCompanions(sample);CompanionShot("strip-failed",strip);
        UpdateCompanions(project);
        Expect(!pet.BubbleOpen,"quiet mode showed alert");
        DeskClick(strip,"收起详情");CompanionShot("strip-folded",strip);
        LoadCompanions();
        Expect(companions.Quiet&&companions.Folded&&strip.ActualHeight<130,"lost desktop settings");
        DeskClick(strip,"展开详情");ToggleQuiet();
        var changed=project.DeepClone();
        changed["id"]="different";
        UpdateCompanions(changed);Expect(pet.BubbleOpen,"project switch missing alert");
        DeskCommand(CaptureDesk(changed),"primary");
        Expect(!Modal,"wrong project action");
        UpdateCompanions(project);
        pet.PetClick();SpeechShot("speech-manual");DeskClick(pet.BubbleView,"核对方案");
        await IdleTest();
        Expect(Modal&&!pet.BubbleOpen,"pet did not open approval");
        Dismiss();
        DeskClick(strip,"问工程师");await IdleTest();Expect(Modal,"desk Q&A unavailable");Dismiss();
    }
    ComboBox Level(string role="")=>Descendants<ComboBox>(Sheet).Single(c=>c.Tag as string=="effort:"+role);
    void PickEffort(string role,string id){
        var picker=Level(role);
        picker.SelectedItem=picker.Items.OfType<ComboBoxItem>().Single(i=>i.Tag as string==id);
        UpdateLayout();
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
    IEnumerable<ComboBox> OtherOptions()=>Descendants<ComboBox>(Sheet).Where(c=>c.Tag==null);
    ComboBox ModelPicker(string role="")=>Descendants<ComboBox>(Sheet).Single(c=>c.Tag as string=="model:"+role);
    async Task WaitModels(){
        for(int i=0;i<100;i++){
            UpdateLayout();
            if(Descendants<Button>(Sheet).Any(b=>b.IsEnabled&&Descendants<TextBlock>(b).Any(t=>t.Text=="刷新列表")))return;
            await Task.Delay(20);
        }
        throw new TimeoutException("model list");
    }
    void PickModel(string role,string id){
        var picker=ModelPicker(role);
        picker.SelectedItem=picker.Items.OfType<ComboBoxItem>().Single(i=>i.Tag as string==id);
        UpdateLayout();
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
        Expect(File.ReadAllText(Path.Combine(root,"Engine","VERSION")).Trim()==VersionText,"client / engine version mismatch");
        Expect(ParseRelease(new JsonObject{["tag_name"]="v"+VersionText})==null,"same version offered");
        Expect(ParseRelease(new JsonObject{["tag_name"]="v1.0"})==null,"old version offered");
        var nextTag=$"v{CurrentVersion.Major}.{CurrentVersion.Minor}.{CurrentVersion.Build+1}";
        var release=JsonNode.Parse("""{"assets":[{"name":"Rosette-Setup.exe","size":101}]}""");
        release["tag_name"]=nextTag;
        var limited=ReleasePage(Repo+"/releases/tag/"+nextTag);
        Expect(NewVersion(limited)==NewVersion(release),"release page fallback");
        try{ParseRelease(limited);throw new Exception("download offered without digest");}catch(InvalidDataException){}
        foreach(var bad in new[]{Repo+"/releases/tag/"+nextTag+"-beta",Repo+".invalid/releases/tag/"+nextTag}){
            try{ReleasePage(bad);throw new Exception("unexpected release URL accepted");}catch(InvalidDataException){}
        }
        release["body"]="# 公告\r\n\r\n**更新说明**\n\n更多信息";
        Expect(ReleaseSummary(release)=="更新说明","release notes preview");
        var assetUrl=Repo+"/releases/download/"+nextTag+"/Rosette-Setup.exe";
        release["assets"][0]["browser_download_url"]=assetUrl;
        Expect(NewVersion(release)!=null,"missing installer suppressed release notice");
        foreach(var flag in new[]{"draft","prerelease"}){
            release[flag]=true;
            try{NewVersion(release);throw new Exception("non-public release advertised");}catch(InvalidDataException){}
            release[flag]=false;
        }
        EnableChecks(true);Expect(File.Exists(AutoMarker),"update opt-in");EnableChecks(false);
        Expect(!File.Exists(AutoMarker),"update opt-out");
        try{ParseRelease(release);throw new Exception("missing digest accepted");}catch(InvalidDataException){}
        release["assets"][0]["digest"]="sha256:"+new string('a',64);
        Expect(ParseRelease(release).Size==101,"release not detected");
        await CheckTransfer(release,nextTag);
        release["assets"][0]["browser_download_url"]=assetUrl.Replace("R0SEele","other");
        try{ParseRelease(release);throw new Exception("unexpected source accepted");}catch(InvalidDataException){}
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
        Expect(meta.Map("templates").Any(t=>t.Value.S("name")=="评审纪要"),"template not saved");Go("home");
        await Snap("home");
        var editor=goalBox;
        editor.Text="保留输入";editor.CaretIndex=2;
        ToggleTheme();
        Expect(dark&&editor==goalBox&&goalBox.Text=="保留输入"&&goalBox.CaretIndex==2,"theme lost editor");
        Expect(JsonNode.Parse(File.ReadAllText(preferences)).S("theme")=="dark","theme not saved");
        editor.Text="";
        await Snap("home-dark");
        Settings();await WaitModels();
        Expect(ModelPicker().Key()=="","missing Codex default");
        PickModel("","demo-standard");
        PickEffort("","medium");
        showStrip.IsChecked=showPet.IsChecked=true;
        await Snap("settings-dark");
        var prefs=OtherOptions().ToArray();
        Expect(prefs[0].Key()=="dark"&&prefs[1].Key()=="100","settings do not reflect active theme");
        prefs[0].SelectedIndex=0;await ClickTest("保存");
        Expect(!dark&&editor==goalBox&&meta.S("codex_model")=="demo-standard","settings lost");
        Expect(meta.S("effort")=="medium"&&strip.IsVisible&&pet.IsVisible,"preferences or companion lost");
        LoadCompanions();
        Expect(companions.Strip&&companions.Pet,"widget persistence");
        CompanionShot("strip-empty",strip);
        SaveDisplay(true,1.1,false);
        dark=false;scale=1;yahei=true;ReadDisplay();
        Expect(dark&&scale==1.1&&!yahei,"saved display preferences not read");
        SaveDisplay(false,1,true);
        Width=950;Height=615;await Snap("small");
        Create("fpga");await Snap("compact");
        await ClickTest("选择文档");await Snap("documents-small");
        await ClickTest("预览模板");UpdateLayout();
        Expect(Descendants<RichTextBox>(Sheet).Any(t=>new System.Windows.Documents.TextRange(t.Document.ContentStart,t.Document.ContentEnd).Text.Contains("{{使用步骤}}")),"template preview");
        await ClickTest("预览模板");
        await ClickTest("清空");await ClickTest("取消");UpdateLayout();
        Expect(Descendants<TextBlock>(Sheet).Any(t=>t.Text=="交付文档  ·  4 份"),"cancel changed draft");
        var compactOptions=OtherOptions().ToArray();
        Expect(compactOptions[0].Key()=="fpga"&&compactOptions[1].Items.OfType<ComboBoxItem>().All(i=>(string)i.Tag!="stm32"),"FPGA family list");
        compactOptions[0].SelectedIndex=1;UpdateLayout();
        Expect(OtherOptions().Skip(1).First().Items.OfType<ComboBoxItem>().Any(i=>(string)i.Tag=="stm32"),"MCU family list");
        Dismiss();
        Width=1216;Height=800;
        string dir=Path.Combine(test,"product");Directory.CreateDirectory(dir);
        draftRoot=dir;idea="开发一套数据采集系统，完成采集板、固件、上位机与验证工具。";
        Create("circuit");await ClickTest("添加模块");UpdateLayout();
        var options=OtherOptions().ToList();
        Expect(options[3].Key()=="apps","additional module");
        options[3].SelectedIndex=1;UpdateLayout();
        var families=OtherOptions().Skip(4).First();
        families.SelectedIndex=1;Expect(families.Key()=="stm32","incorrect module");
        await ClickTest("添加模块");UpdateLayout();
        var targets=Descendants<ComboBox>(Sheet).Where(c=>c.Tag as string=="module-target").ToArray();
        Expect(targets.Length==3&&targets[0].Key()=="pcb"&&targets[1].Key()=="firmware"&&targets[2].Key()=="software","module target recommendation");
        foreach(var goal in targets)goal.SelectedItem=goal.Items.OfType<ComboBoxItem>().Single(i=>i.Tag as string=="source");
        var boxes=Descendants<TextBox>(Sheet).ToArray();boxes[0].Text="多通道采集系统";
        var route=OtherOptions().ElementAt(5);
        route.SelectedIndex=2;
        Expect(Descendants<TextBox>(Sheet).Any(x=>x.Text=="FreeRTOS"),"route picker");
        Expect(ModelPicker().Key()=="demo-standard","new project lost model");
        var perRole=Descendants<Expander>(Sheet).First();perRole.IsExpanded=true;UpdateLayout();
        PickModel("lead","demo-pro");PickModel("review","demo-mini");
        Expect(Level().Key()=="medium"&&!Level("review").Items.OfType<ComboBoxItem>().Any(i=>i.Tag as string=="high"),"reasoning options not filtered");
        PickEffort("lead","high");
        PickEffort("review","low");
        perRole.IsExpanded=false;
        await ClickTest("选择文档");
        await ClickTest("硬件联调");UpdateLayout();
        async Task Group(string name){
            var b=Descendants<Button>(Sheet).Single(b=>b.Tag as string=="group:"+name);
            b.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            await IdleTest();UpdateLayout();
        }
        await Group("开发与集成");
        var build=Descendants<CheckBox>(Sheet).Single(c=>c.Tag as string=="document:build");
        var buildMenu=Descendants<ComboBox>(Sheet).Single(c=>c.Tag as string=="layout:build");
        Expect(!buildMenu.IsEnabled,"unselected template enabled");
        build.IsChecked=true;Expect(buildMenu.IsEnabled,"selected template disabled");
        build.IsChecked=false;
        await Snap("documents-integration");
        await Group("项目交接");
        var picker=Descendants<ComboBox>(Sheet).Single(c=>c.Tag as string=="layout:overview");
        picker.SelectedIndex=1;
        await Snap("documents");SetPalette(true);await Snap("documents-dark");SetPalette(false);
        await ClickTest("应用选择");UpdateLayout();
        Expect(boxes[0].Text=="多通道采集系统"&&ModelPicker().Key()=="demo-standard","draft lost after document selection");
        ToastHost.Visibility=Visibility.Collapsed;await Snap("create");
        SetPalette(true);await Snap("create-dark");SetPalette(false);
        await ClickTest("开始规划");
        await AwaitState("approval");
        Expect(project.Map("documents").Count()==11&&project["documents"]["overview"].S("name")=="精简版","document selection not saved");
        Expect(nodes[0].S("requested_model")=="demo-pro","lead model ignored");
        Expect(nodes[0].S("requested_effort")=="high","architect effort ignored");
        CompanionShot("strip",strip);CompanionShot("pet-wait",pet);
        await TestDesk();
        ShowOffer(NewVersion(release));ToastHost.Visibility=Visibility.Collapsed;
        await Snap("update-offer");ShowOffer(null);
        ProjectModels();await WaitModels();
        Expect(Level("lead").Key()=="high","architect effort not retained");
        PickModel("firmware","@manual");await ClickTest("保存模型");
        Expect(Modal&&Message.Text.Contains("模型 ID"),"empty manual model accepted");
        var manual=Descendants<TextBox>(Sheet).Single(t=>t.Tag as string=="manual:firmware");
        manual.Text="demo/firmware-v2";
        await ClickTest("刷新列表");await WaitModels();
        Expect(manual.Text=="demo/firmware-v2"&&ModelPicker("firmware").Key()=="@manual","model refresh lost input");
        PickModel("lead","demo-standard");
        ToastHost.Visibility=Visibility.Collapsed;
        await Snap("models");SetPalette(true);await Snap("models-dark");SetPalette(false);
        await ClickTest("保存模型");
        Expect(project["role_models"].S("firmware")=="demo/firmware-v2"&&nodes[0].S("requested_model")=="demo-pro","past model changed");
        ToastHost.Visibility=Visibility.Collapsed;
        Expect(project.A("modules").Count==3,"modules not saved");
        Expect(nodes.Count==6&&nodes.Skip(1).All(n=>n.S("state")=="pending"),"unexpected work before confirmation");
        await Snap("flow");
        Go("acceptance");await Snap("acceptance");SetPalette(true);await Snap("acceptance-dark");SetPalette(false);Go("flow");UpdateLayout();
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
        Go("flow");Approve();await IdleTest();await Snap("confirm");
        var cpu=Descendants<ComboBox>(Sheet).Single(c=>c.Tag as string=="arm-target");
        Expect(cpu.Key()==""&&cpu.Items.Count==8,"processor selection missing or assumed");
        var syntaxChoices=Descendants<CheckBox>(Sheet).Where(c=>c.Tag as string=="tool-py").ToList();
        Expect(syntaxChoices.Count==2&&syntaxChoices.All(c=>c.IsChecked==false),"per-file Python choices");
        syntaxChoices[0].IsChecked=true;
        cpu.BringIntoView();await Snap("validation-options");await ClickTest("确认派工");
        var runGraph=world;
        await AwaitState("ready");
        Expect(world==runGraph,"background update recreated graph");
        Expect(project.B("collaboration")&&File.Exists(Path.Combine(project["shared"].S("path"),"hardware","ports.csv")),"shared snapshot absent");
        Expect(nodes[2]["receipt"].Keys("reads").Contains("hardware/ports.csv")&&nodes[4]["receipt"].A("reads").Count==3,"missing transitive inputs");
        Expect(nodes[2]["receipt"].A("bindings").First().S("value")=="115200","missing matched interface");
        Handoffs();await Snap("handoffs");
        var filter=Descendants<ComboBox>(Sheet).Single();filter.SelectedIndex=2;await Snap("handoff-detail");
        Expect(Descendants<TextBlock>(Sheet).Any(t=>t.Text.Contains("两处原文一致")),"interface evidence missing");
        Dismiss();
        Expect(CaptureDesk(project).Percent<100&&CaptureDesk(project).Step==3,"review counted as acceptance");
        CompanionShot("strip-ready",strip);SpeechShot("speech-ready");
        Expect(nodes.All(n=>n.S("state")=="done"&&n.I("attempt")==1),"task loss or duplicate");
        Expect(nodes[1].S("requested_model")=="demo-standard"&&nodes[2].S("requested_model")=="demo/firmware-v2"&&nodes.Last().S("requested_model")=="demo-mini","model dispatch failed");
        Expect(nodes[1].S("requested_effort")=="medium"&&nodes.Last().S("requested_effort")=="low","per-role reasoning ignored");
        Expect(project.Map("skill_installed").Count()>=4,"missing skill assignments");
        Go("skills");await skillLoading;await Snap("installed");Go("flow");
        Expect(File.Exists(Path.Combine(project.S("delivery"),".rosette-report.json")),"no report");
        Expect(project["validation"]["evidence"]["py"].B("passed")&&project["validation"]["evidence"]["py"].I("count")==1,"tool selection did not run on exactly one source");
        var original=project.S("delivery");
        Expect(File.Exists(Path.Combine(original,"docs","ASSEMBLY.md")),"missing assembly document");
        Go("files");EditDocuments();await ClickTest("基础交接");UpdateLayout();
        var overview=Descendants<ComboBox>(Sheet).Single(c=>c.Tag as string=="layout:overview");
        overview.SelectedItem=overview.Items.OfType<ComboBoxItem>().Single(x=>x.Content as string=="评审纪要");
        await ClickTest("保存选择");ToastHost.Visibility=Visibility.Collapsed;
        Expect(project.S("delivery")!=original&&File.Exists(Path.Combine(original,"docs","ASSEMBLY.md"))&&!File.Exists(Path.Combine(project.S("delivery"),"docs","ASSEMBLY.md")),"new document copy changed old delivery");
        Expect(project["documents"]["overview"].S("name")=="评审纪要","custom template ignored");
        PreviewDocument("manual");await IdleTest();await Snap("manual");Dismiss();Go("flow");
        selected="review";Render();await Snap("ready");
        ProjectModels();await WaitModels();PickModel("firmware","");PickModel("","demo-pro");
        await ClickTest("保存模型");
        Act("revise","T2","检查采集异常");await IdleTest();await AwaitState("ready");
        Expect(nodes[1].S("requested_model")=="demo-standard"&&nodes[2].S("requested_model")=="demo-pro","model override reset failed");
        Expect(nodes[1].I("attempt")==1&&nodes[2].I("attempt")==2&&nodes[3].I("attempt")==1&&nodes[4].I("attempt")==2&&nodes[5].I("attempt")==2,"revision scope");
        Go("lessons");
        Lesson(project.A("incidents").Single());UpdateLayout();
        Descendants<TextBox>(Sheet).Single().Text="核对采样异常时的缓冲区处理。";
        await ClickTest("保存经验");ToastHost.Visibility=Visibility.Collapsed;await Snap("lessons");
        Expect(project.A("incidents")[0].S("rule")!="","lesson not kept");
        SaveDecision(nodes[1]);UpdateLayout();
        Descendants<TextBox>(Sheet).Single().Text="先确认串口约定，再分配固件任务。";
        await ClickTest("保存经验");ToastHost.Visibility=Visibility.Collapsed;
        Expect(project.A("matched_rules").Count==2&&project.A("incidents")[0].S("scope")=="project","local decision rule missing");
        await Snap("memory");
        Go("flow");Improve();UpdateLayout();
        Descendants<TextBox>(Sheet).Single().Text="在上位机增加串口丢帧统计";
        await Snap("improve");await ClickTest("开始优化");await AwaitState("ready");
        Expect(nodes[3]["result"].A("files")[0].S("content")=="# offline test\nlost_frames = 0","incomplete batch assembly");
        Expect(nodes[3].I("attempt")==2&&nodes[4].I("attempt")==3&&nodes[2].I("attempt")==2&&nodes.Last().S("role")=="review","wrong optimization scope");
        await Snap("optimized");
        Go("flow");Act("accept");await IdleTest();
        Expect(project.S("status")=="done","accept");
        Expect(CaptureDesk(project).Percent==100,"acceptance missing");
        CompanionShot("pet-done",pet);CompanionShot("strip-done",strip);
        Overview();await ClickTest("复制项目配置");UpdateLayout();
        Expect(Descendants<TextBox>(Sheet).Any(t=>t.Text==project.S("goal")),"clone goal");
        Expect(ModelPicker().Key()=="demo-pro","clone model");
        await ClickTest("选择文档");UpdateLayout();
        Expect(Descendants<ComboBox>(Sheet).Single(c=>c.Tag as string=="layout:overview").Key().StartsWith("user-"),"clone document template");
        await ClickTest("取消");UpdateLayout();
        Descendants<Expander>(Sheet).First().IsExpanded=true;UpdateLayout();
        Expect(ModelPicker("review").Key()=="demo-mini","clone review model");
        Dismiss();
        var zip=Path.Combine(test,"test.zip");
        await engine.Call("export",new{id=pid,native=zip});
        using(var data=ZipFile.OpenRead(zip))Expect(data.Entries.Count==10&&data.GetEntry("Engineering/py/01/verification.json")!=null&&data.GetEntry(".rosette-report.json")!=null&&data.GetEntry("README.md")!=null&&data.GetEntry("docs/USER_GUIDE.md")!=null&&data.GetEntry("docs/ASSEMBLY.md")==null,"incomplete ZIP");
        await DevicesUpdate(false);
        foreach(var id in new[]{"files","log","people","tools","space","devices"}){
            Go(id);await Snap(id);
            if(id=="tools"){
                var toolIds=meta.Map("tools").Select(kv=>kv.Key).ToHashSet(StringComparer.Ordinal);
                var profileIds=meta.Map("profiles").Select(kv=>kv.Key).ToHashSet(StringComparer.Ordinal);
                var extras=profileIds.Except(toolIds).ToArray();
                Expect(toolIds.IsSubsetOf(profileIds)&&extras.Length==1&&extras[0]=="vivimpl","missing software profiles");
                ToolDetail(meta["tools"]["keil"]);await Snap("tool-profile");
                Expect(Descendants<TextBox>(Sheet).Any(t=>t.Text.Contains("app_init")),"Keil profile example");
                SetPalette(true);await Snap("tool-dark");SetPalette(false);Dismiss();
                DeskClick(Body,"Multisim 电路仿真");UpdateLayout();
                Expect(Descendants<TextBox>(Sheet).Any(t=>t.Text.Contains("R2 vout 0 1k")),"Multisim netlist editor");
                await Snap("multisim");
                var analysis=Descendants<ComboBox>(Sheet).First();analysis.SelectedIndex=1;
                SetPalette(true);await Snap("multisim-dark");SetPalette(false);Dismiss();
                var sampleTrace=JsonNode.Parse("""{"summary":"vout 末值 2.5 V · 要求 2.49 至 2.51 V · 3 点","version":"离线界面测试","components":3,"pins":6,"exit":0,"folder":"ToolRuns/Multisim/example","test":{"command":"dc v1 0 5 2.5"},"trace":[[0,0],[2.5,1.25],[5,2.5]]}""");
                Dialog("仿真结果",SimulationResult(sampleTrace),width:640);await Snap("multisim-result");
                Expect(Descendants<System.Windows.Shapes.Polyline>(Sheet).Any(c=>c.Points.Count==3),"Multisim result curve");
                Dismiss();
            }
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
        SpeechShot("speech-question");CompanionShot("pet-question",pet);
        DeskClick(pet.BubbleView,"答复架构师");Expect(Modal,"reply shortcut");await Snap("clarify");
        var reply=Descendants<TextBox>(Sheet).Where(x=>!x.IsReadOnly).Last();
        Expect(Descendants<TextBox>(Sheet).Count(x=>x.IsReadOnly)==2,"questions not selectable");
        await ClickTest("FreeRTOS");
        var attach=(Action<Func<BitmapSource>>)reply.Tag;
        var diagram=new DrawingVisual();
        using(var dc=diagram.RenderOpen()){
            dc.DrawRectangle(Brushes.White,null,new Rect(0,0,380,155));
            var pen=new Pen(C(Wine),3);
            for(int x=12;x<350;x+=64)dc.DrawGeometry(null,pen,Geometry.Parse($"M{x},94v-49h32v49h32"));
            dc.DrawText(new FormattedText("1 kHz    ± 1%",System.Globalization.CultureInfo.InvariantCulture,
                FlowDirection.LeftToRight,new Typeface("Segoe UI"),23,C(Ink),1),new Point(118,110));
        }
        var picture=new RenderTargetBitmap(380,155,96,96,PixelFormats.Pbgra32);picture.Render(diagram);
        attach(()=>picture);UpdateLayout();
        var deletePhoto=Descendants<Button>(Sheet).Single(b=>b.ToolTip as string=="移除图片");
        deletePhoto.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));UpdateLayout();
        Expect(!Descendants<Button>(Sheet).Any(b=>b.ToolTip as string=="移除图片"),"thumbnail was not removed");
        attach(()=>picture);
        await Snap("clarify-image");
        await ClickTest("提交答复");await AwaitState("approval");
        Expect(project.A("decisions").Count==2&&nodes.Skip(1).All(n=>n.I("attempt")==0),"answer or approval lost");
        Expect(project.A("decisions")[1].A("images").Count==1,"image-only answer lost");
        var loaded=await engine.Call("answer_image",new{id=pid,seq=1});
        Expect(loaded.S("png").StartsWith("iVBOR")&&!project.ToJsonString().Contains("iVBOR"),"picture storage");
        Overview();await Snap("decisions");Dismiss();
        Go("tools");ScanFolders();await Snap("scan");await ClickTest("保存并扫描");
        Go("home");idea="协同验证 11 个岗位";team="manual";Create("general");
        await ClickTest("全选岗位");
        var picked=Descendants<TextBlock>(Sheet).Single(b=>b.Text=="已选 11 / 11");
        picked.BringIntoView();Descendants<ScrollViewer>(Sheet).First().ScrollToBottom();await Snap("team");
        await ClickTest("开始规划");await AwaitState("approval");
        Expect(nodes.Count==13&&nodes[11].S("id")=="T11","full team lost tasks");
        Expect(asList,"large teams should open in list view");
        await Snap("team-flow");
        var savedWidth=Width;var savedHeight=Height;
        Width=940;Height=610;await Snap("small-team");SetPalette(true);await Snap("small-team-dark");SetPalette(false);
        Width=savedWidth;Height=savedHeight;
        WindowState=WindowState.Minimized;
        await Poll();
        Expect(strip.IsVisible&&pet.IsVisible,"companions minimized with main window");
        WindowState=WindowState.Normal;
        SaveCompanions(companions with{Strip=false});
        Expect(strip==null&&pet.IsVisible,"hiding strip removed pet");
        SaveCompanions(companions with{Pet=false});Expect(pet==null,"pet did not close");
        SaveCompanions(companions with{Strip=true,Pet=true});
        Go("home");idea="离线验证高云交付";team="auto";draftRoot=dir;Create("fpga");
        UpdateLayout();
        var family=OtherOptions().ElementAt(1);
        family.SelectedItem=family.Items.OfType<ComboBoxItem>().Single(i=>i.Tag as string=="gowin");
        await ClickTest("开始规划");await AwaitState("approval");
        Approve();await IdleTest();await ClickTest("确认派工");
        for(int i=0;i<90&&VisualState(nodes[1])!="fixing";i++){await Task.Delay(100);await Refresh(false);}
        Expect(DisplayStage(project)=="repairing"&&ProgressText().Contains("自动复审")&&project.S("delivery")=="","automated repair missing");
        DeskClick(strip,"task:T1");
        Expect(page=="flow"&&selected=="T1","did not focus active task");
        CompanionShot("strip-repair",strip);
        await Snap("auto-repair");
        WindowState=WindowState.Minimized;
        DeskClick(strip,"暂停");await IdleTest();await AwaitState("paused");
        Expect(WindowState==WindowState.Minimized&&strip.IsVisible,"pause restored the main window");
        CompanionShot("strip-paused",strip);
        DeskClick(strip,"继续");await IdleTest();
        Expect(WindowState==WindowState.Minimized&&IsRunning,"resume failed while minimized");
        await AwaitState("ready");
        Expect(nodes[1].I("attempt")==3&&nodes.Last().I("attempt")==2&&project["repair"].I("round")==1,"repair did not reach re-review");
        WindowState=WindowState.Normal;
        Expect(DisplayStage(project)=="build"&&project.S("delivery")=="","incomplete release was published");
        Expect(CaptureDesk(project).Percent<100&&CaptureDesk(project).Step==2,"blocked build shown as delivered");
        CompanionShot("strip-build",strip);SpeechShot("speech-build");
        Expect(Directory.Exists(project.S("build_input"))&&File.Exists(Path.Combine(project.S("build_input"),"fpga","design.gprj")),"no build inputs");
        Diagnostics(project);await Snap("diagnostics");Dismiss();
        Expect(!project["quality"].B("can_accept")&&!Descendants<TextBlock>(Body).Any(t=>t.Text=="确认验收"),"missing output allowed");
        await Snap("delivery-blocked");
        Discuss(project,"fpga","T1");await IdleTest();await ClickTest("为什么不能烧录？");await ClickTest("发送问题");
        for(int i=0;i<50&&!Descendants<RichTextBox>(Sheet).Any();i++){UpdateLayout();await Task.Delay(45);}
        Expect(Descendants<RichTextBox>(Sheet).Any(),"missing Q&A reply");
        await Snap("consultation");Dismiss();
        InspectPackage(zip);await IdleTest();await Snap("check-package");Dismiss();
        if(Environment.GetEnvironmentVariable("ROSETTE_TEST_PACKAGE") is string sample){
            InspectPackage(sample);await IdleTest();await Snap("external");
            var firstIssue=Descendants<Expander>(Sheet).First();
            firstIssue.IsExpanded=true;await Snap("external-issue");
            await ClickTest("tb_optics_core.v");await ClickTest("返回");
            await ClickTest("README.md");await Snap("external-reading");SetPalette(true);await Snap("external-dark");SetPalette(false);
            var outline=Descendants<ComboBox>(Sheet).Single(c=>c.Tag as string=="outline");
            outline.SelectedIndex=outline.Items.Count-1;await Snap("jump");
            Expect(Descendants<RichTextBox>(Sheet).First().VerticalOffset>0,"outline did not move");
            await ClickTest("源码");Expect(Descendants<TextBox>(Sheet).Any(t=>t.Text.Contains("# ")),"source mode lost");
            await ClickTest("阅读");await ClickTest("返回");await ClickTest("问负责人");await Snap("external-question");Dismiss();
            InspectPackage(sample);await IdleTest();await ClickTest("接手修复");await Snap("take-over");
            Descendants<TextBox>(Sheet).First().Text=dir;
            await ClickTest("建立修复副本");await AwaitState("approval");
            Expect(project.B("adopted")&&nodes[6].S("state")=="pending"&&nodes[6].A("review_notes").Count==5,"legacy repair routing lost");
            await Snap("repair-copy");
        }
        PreviewText("排版验证","sample.md","# 快速检查\n\n> **构建状态** 尚未验证\n\n| 项目 | 结果 |\n| --- | --- |\n| 审查 | 待处理 |\n| 时钟 | 待确认 |\n\n- [x] 已提交源码\n- [ ] 核对时序\n\n~~~verilog\nmodule demo; endmodule\n~~~");
        await Snap("reading-table");Expect(Descendants<RichTextBox>(Sheet).First().Document.Blocks.OfType<System.Windows.Documents.Table>().Any(),"table not rendered");Dismiss();
        File.WriteAllText(Path.Combine(test,"passed.txt"),"Automatic repair, independent re-review, delivery gates, revisions, archived project inspection, consultation, Markdown, companions, offer badge, image-only reply, scan, reasoning, document picker, presets, templates, previews, copy, models, overrides, refresh, migration, updates, welcome, lessons, clarification, routes, WPF, themes, preferences, editor, scroll, graph reuse, scheduler, skills, approval, handoffs, review, revision, export, restore, purge OK");
        Close();
    }
}
