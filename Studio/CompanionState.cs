namespace Rosette;

public partial class Shell {
    sealed record DeskTask(string Id,string Role,string Icon,string Title,string Detail,long Started);
    sealed record DeskState(string Id,string Title,string Key,string Status,string Action,string Message,
        int Submitted,int Total,int Percent,int Step,string Tokens,string Breakdown,DeskTask[] Active){
        public bool Running=>Step>=0 && Key is ("planning" or "working" or "assigning" or "optimizing" or "repairing"
            or "rechecking" or "checking" or "coordinating" or "simulating" or "building");
        public bool Attention=>Key is "clarifying" or "approval" or "ready" or "input" or "build" or "limit" or "tool"
            or "failed" or "changes" or "blocked" or "done" or "evidence" or "budget";
        public int Pose=>Running||Key=="stopping"?1:Key=="done"?3:Key is "failed" or "changes" or "blocked" or "limit"?4:Attention?2:0;
        public string Color=>Pose switch{3=>Green,4=>"Danger",0=>Muted,_=>Wine};
        public string Ratio=>Percent<0?"—":Percent+"%";
        public string Count=>Total==0?"":$"已提交 {Submitted} / {Total} 项";
        public string Summary=>!Running||Active.Length==0?Message:Active.Length==1?
            Active[0].Role+" · "+Active[0].Title:string.Join("、",Active.Select(t=>t.Role))+"正在工作";
        public const string Formula="方案确认、每项专业交付、通过交付检查和最终验收各占一步。\n退回的任务重新计入，只有验收后才会达到 100%。";
    }

    static (string total,string details) DeskTokens(JsonNode usage){
        int turns=usage.I("turns");
        if(turns==0)return ("暂无统计","每轮 Codex 返回后更新。未上报的用量和旧版历史无法补算。");
        long Count(string key)=>long.TryParse(usage.S(key),out var n)?n:0;
        long input=Count("input_tokens"),output=Count("output_tokens");
        string Subtotal(string key,string name)=>usage.I(key+"_reports")==turns?$"   ·   含{name} {Count(key):N0}":"";
        string tip=$"已统计 {turns} 轮 Codex 调用\n输入  {input:N0}"+Subtotal("cached_input_tokens","缓存")
                 +$"\n输出  {output:N0}"+Subtotal("reasoning_output_tokens","推理");
        if(usage.B("legacy")||usage.I("missing")>0)tip+="\n仅含已上报的用量，部分历史未计入。";
        return ((input+output).ToString("N0"),tip);
    }

    DeskState CaptureDesk(JsonNode data){
        var (tokens,breakdown)=DeskTokens(data?["token_usage"]);
        if(data==null)return new("","Rosette · 墨玫","","待机","项目首页","打开或创建项目后，进度会显示在这里。",0,0,-1,-1,tokens,breakdown,[]);
        string key=DisplayStage(data);
        var all=data.A("nodes");
        var tasks=all.Where(n=>n.A("paths").Count>0).ToArray();
        var issues=data["quality"].A("issues").Select(n=>n.S("task")).ToHashSet();
        int submitted=tasks.Count(t=>t.S("state")=="done"&&!issues.Contains(t.S("id")));
        bool approved=tasks.Length>0 && key!="approval";
        bool passed=key is "ready" or "done";
        int step=!approved?0:submitted<tasks.Length?1:!passed?2:3;
        int percent=tasks.Length==0?-1:key=="done"?100:!approved?0:
            (int)Math.Round(100.0*(1+submitted+(passed?1:0))/(tasks.Length+3));
        var active=all.Where(n=>n.S("state")=="active").Select(n=>{
            string role=key=="coordinating"?"lead":n.S("role");
            string work=key switch{
                "simulating"=>"运行工程仿真","building"=>"生成位流与时序报告","coordinating"=>"协调跨模块修复",
                "checking"=>"核对接口与交付目标","rechecking"=>"复核工程与修复结果",_=>n.S("title")};
            string detail=n.S("batch_progress");
            if(detail=="")detail=n.S("brief");
            return new DeskTask(n.S("id"),Role(role),RoleIcon(role),work,detail,
                long.TryParse(n.S("started"),out var time)?time:0);
        }).ToArray();
        var failed=all.FirstOrDefault(n=>n.S("state")=="failed");
        int round=data["repair"].I("round");
        var status=State(key);
        if(round>0&&key is ("repairing" or "rechecking"))status+=$" · 第 {round} 轮";
        var (action,message)=key switch{
            "planning"=>("打开画布","架构师正在梳理需求与接口。"),
            "clarifying"=>("答复架构师",$"架构师有 {data.A("questions").Count} 个问题等你答复。"),
            "approval"=>("核对方案",$"已拟定 {tasks.Length} 项任务，等你确认分工。"),
            "failed"=>("查看问题",failed==null?"任务中断，已保留完成的工作。":Role(failed.S("role"))+" · "+failed.S("title")+" 需要处理"),
            "paused"=>("打开画布","已暂停，可以从保留的进度继续。"),
            "stopping"=>("打开画布","正在停止任务，保留已完成的工作。"),
            "ready"=>("检查交付","交付检查已通过，等你验收。"),
            "done"=>("查看文件","已验收，交付文件可以查看了。"),
            "build"=>("核对构建","需要核对本轮构建结果。"),
            "input"=>("补充资料","工程师需要你补充资料。"),
            "evidence"=>("查看缺项",Brief(data["hold"].S("message"),48)),
            "budget"=>("查看用量",data["validation"].B("local_only")?"已记录本机复验，在线终审等待额度。":"已保留工作进度，额度用完后停止派工。"),
            "tool"=>("配置工具","请检查工程工具的安装和路径。"),
            "limit"=>("查看问题","本轮自动修复已暂停，请查看检查结果。"),
            "changes" or "blocked"=>("查看问题","交付检查未通过，请查看待处理项。"),
            _=>("打开画布","正在安排下一项工作。")
        };
        return new(data.S("id"),data.S("title"),key,status,action,message,submitted,tasks.Length,percent,step,tokens,breakdown,active);
    }
}
