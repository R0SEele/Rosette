namespace Rosette;

public partial class Shell {
    sealed partial class Companion {
        readonly List<(long started,TextBlock text)> clocks=[];
        bool detailsOpen;

        void Tick(){
            if(isPet){BubbleTick();return;}
            var now=DateTimeOffset.UtcNow.ToUnixTimeMilliseconds();
            foreach(var (started,text) in clocks){
                long seconds=Math.Max(0,(now-started)/1000);
                text.Text=seconds>=3600?$"{seconds/3600}:{seconds/60%60:00}:{seconds%60:00}":$"{seconds/60:00}:{seconds%60:00}";
            }
        }
        static Button Mini(string icon,string label,Action action){
            var b=Btn("",action,icon,"bare").Wide(28).Tall(28).Hint(label);
            b.Padding=new Thickness(4);
            System.Windows.Automation.AutomationProperties.SetName(b,label);
            return b;
        }
        static Border Meter(DeskState s,double height){
            var fill=Box(null,s.Color,0,height/2);
            fill.HorizontalAlignment=HorizontalAlignment.Left;
            var track=Box(fill,Line,0,height/2).Tall(height).Hint(DeskState.Formula);
            track.SizeChanged+=(_,_)=>fill.Width=track.ActualWidth*Math.Max(0,s.Percent)/100;
            return track;
        }
        static FrameworkElement Status(DeskState s){
            return H(Box(null,s.Color,0,4).Wide(7).Tall(7).Mid().Gap(0,1,7),
                     Txt(s.Status,13,s.Color,true));
        }
        FrameworkElement Steps(){
            var row=new Grid();
            string[] names=["方案","开发","检查","验收"];
            for(int i=0;i<4;i++){
                bool done=i<state.Step||state.Key=="done";
                bool current=i==state.Step&&state.Key!="done";
                string color=done?Green:current?state.Color:Muted;
                var step=H(done?Ui.Icon("check",14,color).Gap(0,0,3):null,Txt(names[i],12,color,current));
                step.HorizontalAlignment=i==0?HorizontalAlignment.Left:i==3?HorizontalAlignment.Right:HorizontalAlignment.Center;
                row.ColumnDefinitions.Add(new ColumnDefinition());
                Grid.SetColumn(step,i);row.Put(step);
            }
            return row.Hint(DeskState.Formula);
        }
        FrameworkElement Work(){
            var rows=V();
            if(state.Active.Length==0){
                string icon=state.Key switch{
                    "done" or "ready"=>"circle-check","approval"=>"clipboard-list","clarifying"=>"circle-help",
                    "paused"=>"pause",""=>"folder-open",_=>state.Pose==4?"circle-alert":"activity"};
                var label=Txt(state.Message,13.5,Ink,false,true);
                label.TextTrimming=TextTrimming.CharacterEllipsis;
                label.MaxHeight=44;
                var message=Row(Ui.Icon(icon,18,state.Color).Gap(0,0,10),label);
                rows.Put(Tap(message,()=>RunCommand("primary")).Tall(48).Hint(state.Message).Gap(5));
            }else{
                foreach(var task in state.Active){
                    var elapsed=Txt("",12,Muted);
                    elapsed.Typography.NumeralAlignment=FontNumeralAlignment.Tabular;
                    if(task.Started>0)clocks.Add((task.Started,elapsed));
                    var name=Txt(task.Role,12.5,Muted);
                    var line=V(name,Txt(task.Title,14,Ink,true).Gap(0,2));
                    var icon=Box(Ui.Icon(task.Icon,18,Wine),Pale,8,10).Mid().Gap(3,0,11);
                    var end=H(elapsed,Ui.Icon("chevron-right",14,Muted).Gap(6,0,2));
                    var item=Tap(Row(icon,line.Mid().Gap(0,0,8),end),()=>RunCommand("task",task.Id)).Tall(54);
                    item.Tag="task:"+task.Id;
                    var tip=Txt(task.Title+(task.Detail==""?"":"\n"+Brief(task.Detail,130)),13,Ink,false,true);
                    tip.MaxWidth=310;
                    item.ToolTip=new ToolTip{Content=tip,Background=C(Card),BorderBrush=C("Outline"),Padding=new Thickness(9)};
                    rows.Put(item);
                }
            }
            return rows;
        }
        FrameworkElement Actions(){
            var actions=H();
            if(state.Id!="")actions.Put(Btn("问工程师",()=>RunCommand("ask"),"send","bare"));
            if(state.Running||state.Key is "paused" or "failed"){
                bool running=state.Running;
                actions.Put(Btn(running?"暂停":"继续",()=>RunCommand(running?"stop":"resume"),running?"pause":"play").Gap(6));
            }
            actions.Put(Btn(state.Action,()=>RunCommand("primary"),"arrow-up-right","primary").Gap(8));
            actions.HorizontalAlignment=HorizontalAlignment.Right;
            return actions;
        }
        void RenderPanel(){
            clocks.Clear();
            var s=state;
            var head=Row(Mark(26).Mid().Gap(0,0,10),Txt(s.Title,16,Ink,true).Hint(s.Title),
                H(Mini(folded?"chevron-down":"chevron-up",folded?"展开详情":"收起详情",Fold),
                  Mini("x","隐藏悬浮窗",HideWidget)).Gap(6)).Gap(18,13,10,0);
            var body=V(head);
            if(s.Id!=""){
                var percent=Txt(s.Ratio,folded?15:22,s.Color,true).Hint(DeskState.Formula);
                var line=Row(Status(s),Txt(s.Count,12.5,Muted).Gap(12),percent);
                body.Put(line.Gap(19,folded?5:10,19),Meter(s,folded?4:7).Gap(19,7,19,folded?15:0));
                if(!folded)body.Put(Steps().Gap(19,6,19));
            }
            if(!folded){
                var area=Work();
                if(s.Active.Length>0)body.Put(Row(null,Txt($"正在工作  ·  {s.Active.Length}",12.5,Muted,true),
                    Txt("已用时",12,Muted)).Gap(19,15,20,2));
                body.Put(area.Gap(14,s.Active.Length==0?9:0,14,8));
                if(s.Id!=""){
                    var tokens=Row(H(Ui.Icon("database",15,Muted).Gap(0,0,6),Txt("Tokens",13,Muted)),
                        Txt(s.Tokens,14,Ink,true).Gap(9),Txt("用量明细",12.5,Wine,true));
                    var more=Txt(s.Breakdown,12.5,Muted,false,true).Gap(13,0,13,11);
                    more.Visibility=detailsOpen?Visibility.Visible:Visibility.Collapsed;
                    var toggle=Tap(tokens,()=>{
                        detailsOpen=!detailsOpen;
                        more.Visibility=detailsOpen?Visibility.Visible:Visibility.Collapsed;
                    }).Tall(37);
                    toggle.Padding=new Thickness(13,0,13,0);
                    body.Put(Box(V(toggle,more),Paper,0,9).Gap(16,0,16,12));
                }
                body.Put(Rule(),Actions().Gap(10,11,16,13));
            }else if(s.Id=="")body.Put(Txt("待机",13,Muted).Gap(18,5,18,12));
            Content=Box(Scroll(body),Card,0,18,"Outline");
            Tick();
        }
    }
}
