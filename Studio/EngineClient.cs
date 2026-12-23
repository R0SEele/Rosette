global using System.IO;
global using System.Text.Json.Nodes;
global using System.Windows;
global using System.Windows.Controls;
global using System.Windows.Media;
global using System.Windows.Input;
global using System.Windows.Threading;
global using static Rosette.Ui;
using System.Collections.Concurrent;
using System.Diagnostics;
using System.Text;
using System.Text.Json;

namespace Rosette;

internal static class Data {
    public static string S(this JsonNode n,string k=null) => (k==null?n:n?[k])?.ToString()??"";
    public static bool B(this JsonNode n,string k) => n?[k]?.GetValue<bool>()==true;
    public static int I(this JsonNode n,string k) => n?[k]?.GetValue<int>()??0;
    public static JsonArray A(this JsonNode n,string k) => n?[k] as JsonArray??new JsonArray();
    public static IEnumerable<KeyValuePair<string,JsonNode>> Map(this JsonNode n,string k) => n?[k] as JsonObject??new JsonObject();
    public static string[] Keys(this JsonNode n,string k) => n.A(k).Select(x=>x.S()).ToArray();
    public static string When(this JsonNode n,string key) => n?[key]==null?"":DateTimeOffset.FromUnixTimeMilliseconds(n[key].GetValue<long>()).ToLocalTime().ToString("MM/dd  HH:mm:ss");
}

internal sealed class EngineClient : IDisposable {
    readonly ConcurrentDictionary<long,TaskCompletionSource<JsonNode>> requests=new();
    readonly SemaphoreSlim gate=new(1,1);
    readonly Process worker;
    readonly StringBuilder errors=new();
    long seq;
    public EngineClient(string root,string dataFolder,bool testing){
        root=Path.Combine(root,"Engine");
        var start=new ProcessStartInfo(Path.Combine(root,"runtime","python.exe")){
            WorkingDirectory=root,UseShellExecute=false,CreateNoWindow=true,
            RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true,
            StandardInputEncoding=new UTF8Encoding(false),StandardOutputEncoding=Encoding.UTF8,StandardErrorEncoding=Encoding.UTF8
        };
        foreach(var item in new[]{"-I","-B","-u","desktop.py"})start.ArgumentList.Add(item);
        start.ArgumentList.Add(testing?"--offline-test":"--data");start.ArgumentList.Add(dataFolder);
        worker=Process.Start(start);
        worker.ErrorDataReceived+=(_,e)=>{if(e.Data!=null&&errors.Length<1200)errors.AppendLine(e.Data);};
        worker.BeginErrorReadLine();
        _=Read();
    }
    public bool Connected=>!worker.HasExited;
    async Task Read(){
        try{
            while(await worker.StandardOutput.ReadLineAsync().ConfigureAwait(false) is string line){
                var r=JsonNode.Parse(line);
                if(!requests.TryRemove(r["id"].GetValue<long>(),out var waiter))continue;
                if(r["error"]!=null)waiter.TrySetException(new InvalidOperationException(r.S("error")));
                else waiter.TrySetResult(r["value"]);
            }
        }catch(Exception e){errors.AppendLine(e.Message);}
        finally{
            foreach(var pending in requests.Values)pending.TrySetException(new IOException("服务已退出，请重启 Rosette。\n"+errors));
        }
    }
    public async Task<JsonNode> Call(string path,object data=null){
        var id=Interlocked.Increment(ref seq);
        var completion=new TaskCompletionSource<JsonNode>(TaskCreationOptions.RunContinuationsAsynchronously);
        requests[id]=completion;
        try{
            var line=JsonSerializer.Serialize(new{id,path,data});
            await gate.WaitAsync().ConfigureAwait(false);
            try{await worker.StandardInput.WriteLineAsync(line).ConfigureAwait(false);}
            finally{gate.Release();}
            return await completion.Task.ConfigureAwait(false);
        }finally{requests.TryRemove(id,out _);}
    }
    public void Dispose(){
        try{
            if(!worker.HasExited){
                worker.StandardInput.Close(); // EOF lets the adapter stop all its current subprocesses.
                if(!worker.WaitForExit(12000))worker.Kill(entireProcessTree:true);
            }
        }catch(InvalidOperationException){}
        worker.Dispose();
    }
}

// The UI and scheduler have independent lifetimes. The worker rechecks dependencies
// atomically before accepting each dispatch, including after cancellation.
internal sealed class Scheduler(EngineClient service) {
    int offset;
    public event Action<string> Fault;
    public static IEnumerable<(string project,string task)> Select(JsonArray queue,int start){
        var jobs=queue.Select(j=>new{
            Key=j.S("id"),Limit=j.I("limit"),Status=j.S("status"),
            Active=j.A("nodes").Count(n=>n.S("state")=="active"),
            Done=j.A("nodes").Where(n=>n.S("state")=="done").Select(n=>n.S("id")).ToHashSet(),
            Nodes=j.A("nodes")
        }).ToList();
        int capacity=queue.Select(j=>j.I("capacity")).DefaultIfEmpty(3).Max();
        if(capacity<1)capacity=3;
        int free=capacity-jobs.Sum(j=>j.Active);
        var ready=jobs.Select(j=>j.Nodes.Where(n=>n.S("state")=="pending" && n.Keys("depends").All(j.Done.Contains))
              .Take(j.Status is "working" or "planning"?Math.Max(0,j.Limit-j.Active):0).ToList()).ToArray();
        for(int pass=0;pass<capacity&&free>0;pass++){
            for(int k=0;k<jobs.Count&&free>0;k++){
                int i=(k+start)%jobs.Count;
                if(pass>=ready[i].Count)continue;
                free--;
                yield return (jobs[i].Key,ready[i][pass].S("id"));
            }
        }
    }
    public async Task Run(CancellationToken stop){
        var failures=0;
        while(!stop.IsCancellationRequested){
            try{
                var q=(await service.Call("queue").ConfigureAwait(false)).AsArray();
                foreach(var (id,task) in Select(q,offset)){
                    stop.ThrowIfCancellationRequested();
                    await service.Call("dispatch",new{id,task}).ConfigureAwait(false);
                    offset=(offset+1)%q.Count;
                }
                failures=0;
                await Task.Delay(q.Count==0?750:240,stop).ConfigureAwait(false);
            }catch(OperationCanceledException){break;}
            catch(Exception ex){
                if(stop.IsCancellationRequested)break;
                if(++failures==1)Fault?.Invoke(ex.Message);
                if(!service.Connected)break;
                try{await Task.Delay(2500,stop).ConfigureAwait(false);}catch(OperationCanceledException){break;}
            }
        }
    }
}
