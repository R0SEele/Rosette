using System.Windows.Controls.Primitives;
using System.Windows.Media.Imaging;

namespace Rosette;

public partial class Shell {
    sealed partial class Companion {
        Image avatar;
        Popup speech;
        bool automatic;
        readonly Dictionary<string,string> announced=new();
        int remaining;
        readonly DispatcherTimer animation=new(){Interval=TimeSpan.FromMilliseconds(160)};
        static readonly Lazy<BitmapImage> Sheet=new(()=>new BitmapImage(new Uri("pack://application:,,,/Pet.png")));
        static readonly BitmapSource[,] Frames=new BitmapSource[8,4];
        int row,ticks,greeting;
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

        internal bool BubbleOpen=>speech?.IsOpen==true;
        internal FrameworkElement BubbleView{get;private set;}
        void InitPet(){
            Width=112;Height=128;Cursor=Cursors.Hand;
            Content=avatar=Sprite(0,0,2);
            speech=new Popup{
                PlacementTarget=this,AllowsTransparency=true,StaysOpen=true,Focusable=false,
                Placement=PlacementMode.Custom,
                CustomPopupPlacementCallback=(size,target,offset)=>[
                    new(new Point(target.Width-size.Width,-size.Height),PopupPrimaryAxis.Horizontal),
                    new(new Point(0,-size.Height),PopupPrimaryAxis.Horizontal),
                    new(new Point(target.Width-size.Width,target.Height),PopupPrimaryAxis.Horizontal),
                    new(new Point(0,target.Height),PopupPrimaryAxis.Horizontal)]
            };
            animation.Tick+=(_,_)=>{
                int step=++ticks%32;
                if(greeting>0){avatar.Source=Frame(7,4-greeting--);return;}
                int frame=row switch{
                    5=>step/4%4,6=>step/5%4,
                    _ when step==17=>1,
                    1=>step/2%2==0?0:2,
                    _=>step is 4 or 5 or 6?2:step is 21 or 22?3:0
                };
                avatar.Source=Frame(row,frame);
            };
            if(!testing&&SystemParameters.ClientAreaAnimation)animation.Start();
        }
        void RefreshPet(DeskState before){
            row=state.Key switch{
                "paused"=>5,"checking" or "rechecking" or "coordinating"=>6,_=>state.Pose
            };
            avatar.Source=Frame(row,0);
            ToolTip=state.Title+"  ·  "+state.Status+"\n单击查看工作，双击回到画布";
            if(state.Id!=before?.Id||state.Key!=before?.Key){
                CloseBubble();
                greeting=0;
                if(!state.Attention)announced.Remove(state.Id);
                else if(!quiet&&announced.GetValueOrDefault(state.Id)!=state.Key){
                    announced[state.Id]=state.Key;
                    if(testing||IsLoaded)ShowBubble(true);
                    else Dispatcher.BeginInvoke(()=>{if(IsVisible&&state.Attention&&!quiet)ShowBubble(true);},DispatcherPriority.ContextIdle);
                }
            }else if(automatic&&quiet)CloseBubble();
            else if(BubbleOpen)DrawBubble();
        }
        internal void PetClick(){
            if(animation.IsEnabled)greeting=4;
            if(BubbleOpen&&!automatic)CloseBubble();
            else ShowBubble(false);
        }
        void ShowBubble(bool alert){
            automatic=alert;
            remaining=alert?12:25;
            DrawBubble();
            ToolTipService.SetIsEnabled(this,false);
            speech.IsOpen=true;
        }
        void BubbleTick(){
            if(!BubbleOpen||BubbleView.IsMouseOver||BubbleView.IsKeyboardFocusWithin||IsMouseOver)return;
            if(--remaining<=0)CloseBubble();
        }
        void CloseBubble(){
            if(speech!=null){
                speech.IsOpen=false;
                ToolTipService.SetIsEnabled(this,true);
            }
            remaining=0;automatic=false;
        }
        void DrawBubble(){
            var s=state;
            var title=Txt(s.Title,13,Ink,true).Hint(s.Title);
            var top=Row(null,title,H(
                Mini(quiet?"bell-off":"bell",quiet?"恢复提醒":"免打扰",host.ToggleQuiet),
                Mini("x","关闭气泡",CloseBubble)));
            var message=Txt(s.Summary,14,Ink,true,true);
            message.MaxHeight=44;message.TextTrimming=TextTrimming.CharacterEllipsis;
            var body=V(top.Gap(15,8,6),message.Gap(15,5,15));
            if(s.Id!=""){
                body.Put(Row(Status(s),new Grid(),Txt(s.Percent<0?"":s.Ratio,13,s.Color,true)).Gap(15,6,15));
                if(s.Percent>=0)body.Put(Meter(s,4).Gap(15,6,15));
            }
            var actions=H(Mini("monitor",showingStrip?"隐藏悬浮窗":"显示悬浮窗",()=>RunCommand("strip")));
            if(s.Id!="")actions.Put(Btn("问工程师",()=>RunCommand("ask"),"","bare").Gap(4));
            var main=Btn(s.Action,()=>RunCommand("primary"),"arrow-up-right","primary");
            body.Put(Row(actions,new Grid(),main).Gap(12,11,13,13));
            var card=Box(body,Card,0,16,"Outline").Wide(288);
            TextBlock.SetFontFamily(card,host.FontFamily);
            card.PreviewKeyDown+=(_,e)=>{if(e.Key==Key.Escape){e.Handled=true;CloseBubble();}};
            BubbleView=card;
            speech.Child=testing?new Border{Child=card,Opacity=0,IsHitTestVisible=false}:card;
        }
    }
}
