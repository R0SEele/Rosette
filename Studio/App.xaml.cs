namespace Rosette;
public partial class App:Application{
    Mutex instance;
    protected override void OnStartup(StartupEventArgs e){
        base.OnStartup(e);
        bool check=e.Args.Length==2&&e.Args[0]=="--offline-test";
        var test=check?Path.GetFullPath(e.Args[1]):null;
        if(check){
            if(Directory.Exists(test)&&Directory.EnumerateFileSystemEntries(test).Any()){Shutdown(9);return;}
            Directory.CreateDirectory(test);
        }
        instance=new Mutex(true,@"Local\Rosette-Studio"+(check?"-"+Environment.ProcessId:""),out var first);
        if(!first){MessageBox.Show("Rosette 已在运行，请从任务栏打开。","墨玫");Shutdown();return;}
        DispatcherUnhandledException+=(_,args)=>{
            args.Handled=true;
            if(check){File.WriteAllText(Path.Combine(test,"exception.txt"),args.Exception.ToString());Shutdown(2);}
            else MessageBox.Show(args.Exception.Message,"Rosette");
        };
        MainWindow=new Shell(test);
        MainWindow.Show();
    }
    protected override void OnExit(ExitEventArgs e){instance?.Dispose();base.OnExit(e);}
}
