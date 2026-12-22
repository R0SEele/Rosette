Unicode True
RequestExecutionLevel user
ManifestDPIAware true
SetCompressor /SOLID lzma
SetCompressorDictSize 16
!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "FileFunc.nsh"
!include "x64.nsh"
!define REG "Software\Microsoft\Windows\CurrentVersion\Uninstall\Rosette"
Name "Rosette · 墨玫 ${VERSION}"
OutFile "${OUTPUT}"
InstallDir "$LOCALAPPDATA\Programs\Rosette"
InstallDirRegKey HKCU "${REG}" "InstallLocation"
VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "Rosette"
VIAddVersionKey "CompanyName" "Rosette"
VIAddVersionKey "LegalCopyright" "Rosette"
VIAddVersionKey "FileDescription" "Rosette Desktop Setup"
VIAddVersionKey "FileVersion" "${VERSION}"
!define MUI_ICON "..\Brand\Rosette.ico"
!define MUI_UNICON "..\Brand\Rosette.ico"
!define MUI_WELCOMEPAGE_TITLE "安装 Rosette · 墨玫"
!define MUI_WELCOMEPAGE_TEXT "Windows x64 工程协作工作台$\r$\n$\r$\n安装到当前账户。已有便携版用户请选一个新目录，首次启动时可复制旧版数据。$\r$\n$\r$\n实际规划需要登录本机 Codex CLI。工程软件请按项目需要自行安装。"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\Rosette.exe"
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"

!macro CheckClosed
    System::Call 'kernel32::OpenMutexW(i 0x100000,i 0,w "Local\Rosette-Studio")p.r0'
    ${If} $0 P<> 0
        System::Call 'kernel32::CloseHandle(p r0)'
        MessageBox MB_ICONEXCLAMATION|MB_OK "请先退出正在运行的 Rosette。" /SD IDOK
        Abort
    ${EndIf}
!macroend
Var Isolated
Function .onInit
    ${IfNot} ${RunningX64}
        MessageBox MB_ICONSTOP|MB_OK "需要 64 位 Windows。" /SD IDOK
        Abort
    ${EndIf}
    !insertmacro CheckClosed
    ${GetParameters} $0
    ClearErrors
    ${GetOptions} "$0" "/ISOLATED" $1
    IfErrors +2
    StrCpy $Isolated "1"
FunctionEnd

Section "Rosette 主程序与运行环境" App
    SectionIn RO
    !insertmacro CheckClosed
    IfFileExists "$INSTDIR\installed.flag" allowed
    IfFileExists "$INSTDIR\*.*" 0 allowed
    MessageBox MB_ICONSTOP|MB_OK "请选择新的空文件夹，避免覆盖已有文件。" /SD IDOK
    Abort
    allowed:
    SetOutPath "$INSTDIR"
    File /r "${STAGING}\payload\*"
    WriteUninstaller "$INSTDIR\Uninstall.exe"
    ${If} $Isolated != "1"
        WriteRegStr HKCU "${REG}" "DisplayName" "Rosette · 墨玫"
        WriteRegStr HKCU "${REG}" "InstallLocation" "$INSTDIR"
        WriteRegStr HKCU "${REG}" "DisplayVersion" "${VERSION}"
        WriteRegStr HKCU "${REG}" "DisplayIcon" "$INSTDIR\Rosette.exe"
        WriteRegStr HKCU "${REG}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
        WriteRegDWORD HKCU "${REG}" "NoModify" 1
        WriteRegDWORD HKCU "${REG}" "NoRepair" 1
        CreateShortcut "$SMPROGRAMS\Rosette.lnk" "$INSTDIR\Rosette.exe"
    ${EndIf}
SectionEnd

Section "桌面快捷方式" Shortcut
    ${If} $Isolated != "1"
        CreateShortcut "$DESKTOP\Rosette.lnk" "$INSTDIR\Rosette.exe"
    ${EndIf}
SectionEnd
!insertmacro MUI_FUNCTION_DESCRIPTION_BEGIN
  !insertmacro MUI_DESCRIPTION_TEXT ${App} "安装桌面客户端、执行引擎和内置技能。"
  !insertmacro MUI_DESCRIPTION_TEXT ${Shortcut} "在当前用户桌面添加 Rosette 快捷方式。"
!insertmacro MUI_FUNCTION_DESCRIPTION_END

Section "Uninstall"
    !insertmacro CheckClosed
    IfFileExists "$INSTDIR\installed.flag" +2
    Abort
    ReadRegStr $0 HKCU "${REG}" "InstallLocation"
    ${If} $0 == "$INSTDIR"
        MessageBox MB_ICONQUESTION|MB_YESNO|MB_DEFBUTTON2 "同时删除此账户的项目数据库、模板、个人经验和设置吗？选择「否」将保留这些数据。产品工作区和已交付文件始终保留。" /SD IDNO IDNO retain
        Delete "$LOCALAPPDATA\Rosette\data\Rosette.sqlite3"
        Delete "$LOCALAPPDATA\Rosette\data\desktop.json"
        Delete "$LOCALAPPDATA\Rosette\data\display.json"
        Delete "$LOCALAPPDATA\Rosette\data\companions.json"
        Delete "$LOCALAPPDATA\Rosette\data\welcome.done"
        Delete "$LOCALAPPDATA\Rosette\data\update.enabled"
        Delete "$LOCALAPPDATA\Rosette\data\update.background"
        RMDir "$LOCALAPPDATA\Rosette\data"
        RMDir "$LOCALAPPDATA\Rosette"
        retain:
        DeleteRegKey HKCU "${REG}"
        Delete "$DESKTOP\Rosette.lnk"
        Delete "$SMPROGRAMS\Rosette.lnk"
    ${EndIf}
    !include "${STAGING}\remove.nsh"
    Delete "$INSTDIR\Uninstall.exe"
    RMDir "$INSTDIR"
SectionEnd
