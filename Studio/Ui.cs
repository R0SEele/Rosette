using System.Windows.Media.Imaging;
using System.Windows.Shapes;
using WPath=System.Windows.Shapes.Path;
using System.Windows.Controls.Primitives;

namespace Rosette;

internal static partial class Ui {
    public static T Gap<T>(this T el,double left=0,double top=0,double right=0,double bottom=0) where T:FrameworkElement{
        el.Margin=new Thickness(left,top,right,bottom);return el;
    }
    public static T Wide<T>(this T el,double width) where T:FrameworkElement{el.Width=width;return el;}
    public static T Tall<T>(this T el,double height) where T:FrameworkElement{el.Height=height;return el;}
    public static T Hint<T>(this T el,string hint) where T:FrameworkElement{el.ToolTip=hint;return el;}
    public static T Mid<T>(this T el) where T:FrameworkElement{el.VerticalAlignment=VerticalAlignment.Center;return el;}
    public static IEnumerable<T> Descendants<T>(DependencyObject root) where T:DependencyObject{
        for(int i=0;i<VisualTreeHelper.GetChildrenCount(root);i++){
            var child=VisualTreeHelper.GetChild(root,i);
            if(child is T match)yield return match;
            foreach(var sub in Descendants<T>(child))yield return sub;
        }
    }
    public static void Put(this Panel p,params UIElement[] kids){foreach(var el in kids)if(el!=null)p.Children.Add(el);}
    public static StackPanel V(params UIElement[] kids){var p=new StackPanel();p.Put(kids);return p;}
    public static StackPanel H(params UIElement[] kids){var p=new StackPanel{Orientation=Orientation.Horizontal,VerticalAlignment=VerticalAlignment.Center};p.Put(kids);return p;}
    public static WrapPanel Wrap(params UIElement[] kids){var p=new WrapPanel();p.Put(kids);return p;}
    public static DockPanel Row(UIElement start,UIElement middle,UIElement end=null){
        var p=new DockPanel();
        if(start!=null){DockPanel.SetDock(start,Dock.Left);p.Put(start);}
        if(end!=null){DockPanel.SetDock(end,Dock.Right);p.Put(end);}
        p.Put(middle);return p;
    }
    public static DockPanel Col(UIElement top,UIElement middle,UIElement bottom=null){
        var p=new DockPanel();
        if(top!=null){DockPanel.SetDock(top,Dock.Top);p.Put(top);}
        if(bottom!=null){DockPanel.SetDock(bottom,Dock.Bottom);p.Put(bottom);}
        p.Put(middle);return p;
    }
    public static Grid GridOf(params UIElement[] kids){var g=new Grid();g.Put(kids);return g;}
    public static Border Box(UIElement child=null,string color=Card,double pad=0,double rounding=0,string border=null){
        return new Border{Child=child,Padding=new Thickness(pad),CornerRadius=new CornerRadius(rounding),Background=C(color),
             BorderBrush=border==null?null:C(border),BorderThickness=new Thickness(border==null?0:1)};
    }
    public static Border Rule()=>Box(null,Line).Tall(1);
    public static ScrollViewer Scroll(UIElement child)=>new(){Content=child,VerticalScrollBarVisibility=ScrollBarVisibility.Auto,HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled,PanningMode=PanningMode.VerticalOnly};
    public static TextBlock Txt(string text,double size=14,string color=Ink,bool bold=false,bool wrap=false){
        return new TextBlock{Text=text,FontSize=size,Foreground=C(color),FontWeight=bold?FontWeights.SemiBold:FontWeights.Normal,
          TextWrapping=wrap?TextWrapping.Wrap:TextWrapping.NoWrap,TextTrimming=wrap?TextTrimming.None:TextTrimming.CharacterEllipsis,VerticalAlignment=VerticalAlignment.Center};
    }
    public static TextBlock Desc(string s){
        var body=Txt(s,14,Muted,false,true).Gap(0,5,0,5);
        body.LineHeight=22;
        return body;
    }
    public static TextBlock Serif(string text,double size=26,bool italic=false){
        var b=Txt(text,size);b.FontFamily=new FontFamily("Georgia");b.FontStyle=italic?FontStyles.Italic:FontStyles.Normal;return b;
    }
    public static TextBlock Label(string text)=>Txt(text,14,Ink,true,true).Gap(0,14,0,6);
    public static TextBlock Mono(string t)=>new(){Text=t,FontFamily=new FontFamily("Cascadia Mono,Consolas,Microsoft YaHei UI"),FontSize=13,LineHeight=20,Foreground=C(Muted),TextWrapping=TextWrapping.Wrap};
    public static Expander Section(string title,UIElement content,bool open=false)=>new(){
        Header=Txt(title,14,Ink,true,true),Content=content,IsExpanded=open,Foreground=C(Ink),HorizontalContentAlignment=HorizontalAlignment.Stretch};
    public static FrameworkElement Icon(string key,double size=17,string color=Ink){
        var path=new WPath{Data=Geometry.Parse(Glyphs.Paths.GetValueOrDefault(key,"M5 12H19M12 5V19")),Stroke=C(color),StrokeThickness=1.75,StrokeStartLineCap=PenLineCap.Round,StrokeEndLineCap=PenLineCap.Round,StrokeLineJoin=PenLineJoin.Round};
        var cn=new Canvas{Height=24,Width=24};cn.Children.Add(path);
        return new Viewbox{Child=cn,Height=size,Width=size,VerticalAlignment=VerticalAlignment.Center};
    }
    public static Border Mark(double size){
        var logo=Box(null,"Mark").Wide(size).Tall(size);
        logo.OpacityMask=new ImageBrush(new BitmapImage(new Uri("pack://application:,,,/Rosette.png")));
        RenderOptions.SetBitmapScalingMode(logo,BitmapScalingMode.HighQuality);return logo;
    }
    public static Button Tap(UIElement content,Action on,string bg="Transparent",string border=null,double pad=0){
        var b=new Button{Content=content,Background=C(bg),HorizontalContentAlignment=HorizontalAlignment.Stretch,Padding=new Thickness(pad),
            BorderBrush=border==null?null:C(border),BorderThickness=new Thickness(border==null?0:1)};
        b.Click+=(_,_)=>on();return b;
    }
    public static Button Btn(string text,Action on,string key="",string type="normal"){
        string color=type switch{"primary" or "dark"=>OnFill,"danger"=>"Danger","bare"=>Muted,"rose"=>Wine,_=>Ink};
        var b=Tap(H(key==""?null:Icon(key,16,color).Gap(0,0,text==""?0:7),text==""?null:Txt(text,13,color,true)),on,
             type switch{"primary"=>Wine,"dark"=>Ink,"rose"=>Pale,"bare"=>"Transparent",_=>Card},
             type is "normal" or "danger"?Line:null);
        b.HorizontalContentAlignment=HorizontalAlignment.Center;b.Padding=new Thickness(text==""?8:12,7, text==""?8:12,7);
        b.VerticalAlignment=VerticalAlignment.Center;
        return b;
    }
    public static TextBox Input(string text="",int lines=1,int max=1200,bool locked=false){
        return new(){Text=text??"",FontSize=14,MaxLength=max,AcceptsReturn=lines>1,MinHeight=lines==1?36:lines*22+16,
            MaxHeight=lines>1?Math.Max(160,lines*25+24):42,VerticalContentAlignment=lines>1?VerticalAlignment.Top:VerticalAlignment.Center,
            TextWrapping=lines>1?TextWrapping.Wrap:TextWrapping.NoWrap,VerticalScrollBarVisibility=lines>1?ScrollBarVisibility.Auto:ScrollBarVisibility.Disabled,IsReadOnly=locked};
    }
    public static CheckBox Check(string s,bool value=false)=>new(){Content=Txt(s,13),IsChecked=value,VerticalAlignment=VerticalAlignment.Center};
    public static ComboBox Select(IEnumerable<(string key,string name)> values,string current=""){
        var b=new ComboBox{MinHeight=34,FontSize=13,Foreground=C(Ink)};
        foreach(var (key,name) in values){
            var entry=new ComboBoxItem{Content=name,Tag=key};
            b.Items.Add(entry);if(key==current)b.SelectedItem=entry;
        }
        if(b.SelectedIndex<0&&b.Items.Count>0)b.SelectedIndex=0;
        return b;
    }
    public static string Key(this ComboBox cb)=>(cb.SelectedItem as ComboBoxItem)?.Tag as string??"";
    public static Border Tag(string label,bool ok=false){
        var b=Box(Txt(label,12,ok?Green:Wine,true),ok?"SuccessPanel":Pale,0,5);b.Padding=new Thickness(9,4,9,4);
        b.VerticalAlignment=VerticalAlignment.Center;b.HorizontalAlignment=HorizontalAlignment.Left;return b;
    }
    public static FrameworkElement PageHead(string title,string note="",UIElement actions=null)=>Row(null,V(Txt(title,23,Ink,true),note==""?null:Desc(note)),actions).Gap(0,0,0,22);
    public static FrameworkElement ListItem(string icon,string title,string text,FrameworkElement actions=null){
        return V(Row(Box(Icon(icon,18,Wine),"IconPanel",10,9).Mid().Gap(0,0,14),V(Txt(title,14,Ink,true,true),string.IsNullOrEmpty(text)?null:Desc(text)).Mid(),actions?.Gap(12)).Gap(0,13,0,13),Rule());
    }
    public static FrameworkElement Empty(string title,string note)=>Box(V(Txt(title,17,Ink,true),Desc(note)),Paper,22,10,Line);
}
