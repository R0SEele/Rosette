namespace Rosette;

// XAML looks up dynamic resources. C# controls share mutable brushes so a theme
// change preserves the visual tree, focus, scroll position and unsaved edits.
internal static partial class Ui {
    public const string Ink="Ink", Muted="Muted", Wine="Accent", Pale="AccentPanel",
        Paper="Paper", Line="Line", Green="Success", Card="Card", OnFill="OnFill";
    static readonly (string Key,string Light,string Dark)[] Palette = [
        ("Window",      "#FEFDFC", "#19191D"),
        ("Side",        "#F4F2EE", "#131317"),
        (Card,          "#FFFFFF", "#25252B"),
        (Paper,         "#F9F8F6", "#202026"),
        (Ink,           "#211F1D", "#F4F2F0"),
        (Muted,         "#605C58", "#C1BDC4"),
        ("Nav",         "#46413E", "#DCD8DF"),
        ("Shortcut",    "#D7D2CD", "#49454D"),
        (OnFill,        "#FFFFFF", "#201A1E"),
        ("Hint",        "#726E6B", "#ABA8B1"),
        (Wine,          "#862F45", "#FFA7BB"),
        (Pale,          "#F7E8EB", "#482B37"),
        ("ActiveNav",   "#EDDFDF", "#402934"),
        ("IconPanel",   "#F6EFEC", "#3A2B34"),
        ("SuccessPanel","#E4F2EB", "#1C3A32"),
        (Green,         "#1C6852", "#84DFBF"),
        ("Danger",      "#A72339", "#FF9AA3"),
        (Line,          "#E4DFDA", "#3C3B43"),
        ("Outline",     "#D3CDC8", "#57545E"),
        ("Focus",       "#A0475E", "#FC9EB5"),
        ("Hover",       "#10000000","#16FFFFFF"),
        ("Pressed",     "#20000000","#26FFFFFF"),
        ("Selection",   "#BC7589", "#CA637F"),
        ("Overlay",     "#54231F20","#9007080A"),
        ("Track",       "#C4BFBB", "#5A5862"),
        ("Handle",      "#827D7A", "#9D99A6"),
        ("Canvas",      "#F8F7F4", "#1C1C21"),
        ("Dot",         "#D7D2CD", "#3C3C46"),
        ("Connector",   "#B4AEA7", "#6C6976"),
        ("LinkFocus",   "#AE6878", "#DC8299"),
        ("NodeFocus",   "#FFF7F7", "#382731"),
        ("Mark",        "#000000", "#FAF7F5")
    ];
    static readonly Dictionary<string,SolidColorBrush> BrushesByRole=new();
    public static Brush C(string key)=>key=="Transparent"?Brushes.Transparent:BrushesByRole[key];
    public static void SetPalette(bool dark){
        foreach(var (key,day,night) in Palette){
            var color=(Color)ColorConverter.ConvertFromString(dark?night:day);
            if(BrushesByRole.TryGetValue(key,out var shared))shared.Color=color;
            else BrushesByRole[key]=new SolidColorBrush(color);
            var resource=new SolidColorBrush(color);
            resource.Freeze();
            Application.Current.Resources["Rosette."+key]=resource;
        }
    }
}
