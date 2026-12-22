namespace Rosette;
public partial class App:Application{
    Mutex instance;
    protected override void OnStartup(StartupEventArgs e){
        base.OnStartup(e);
        if(e.Args.Length==2&&e.Args[0]=="--update-check"){
            ShutdownMode=ShutdownMode.OnExplicitShutdown;
            _=Probe(e.Args[1]);
            return;
        }
        bool check=e.Args.Length==2&&e.Args[0]=="--offline-test";
        var test=check?Path.GetFullPath(e.Args[1]):null;
        if(check){
            if(Directory.Exists(test)&&Directory.EnumerateFileSystemEntries(test).Any()){Shutdown(9);return;}
            Directory.CreateDirectory(test);
        }
        instance=new Mutex(true,@"Local\Rosette-Studio"+(check?"-"+Environment.ProcessId:""),out var first);
        if(!first){MessageBox.Show("Rosette 正在运行或安装更新，请从任务栏打开或稍后重试。","墨玫");Shutdown();return;}
        DispatcherUnhandledException+=(_,args)=>{
            args.Handled=true;
            if(check){File.WriteAllText(Path.Combine(test,"exception.txt"),args.Exception.ToString());Shutdown(2);}
            else MessageBox.Show(args.Exception.Message,"Rosette");
        };
        MainWindow=new Shell(test);
        MainWindow.Show();
    }
    async Task Probe(string expected){
        int code=1;
        var state=Path.Combine(Path.GetTempPath(),"Rosette-probe-"+Guid.NewGuid().ToString("N"));
        try{
            var root=AppContext.BaseDirectory;
            if(typeof(App).Assembly.GetName().Version.ToString(3)!=expected||
               File.ReadAllText(Path.Combine(root,"Engine","VERSION")).Trim()!=expected)return;
            Directory.CreateDirectory(state);
            using var engine=new EngineClient(root,state,true);
            var info=await engine.Call("info").WaitAsync(TimeSpan.FromSeconds(55));
            if(info.S("app")=="Rosette")code=0;
        }catch{code=1;}
        finally{
            try{if(Directory.Exists(state))Directory.Delete(state,true);}catch(Exception ex) when(ex is IOException or UnauthorizedAccessException){}
            Shutdown(code);
        }
    }
    protected override void OnExit(ExitEventArgs e){instance?.Dispose();base.OnExit(e);}
}
