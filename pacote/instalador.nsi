; Alequizão Remoto — desenvolvido por Alequizão (instagram.com/alequizao)
; Instalador (Windows). Pede administrador uma vez para: tarefa agendada com privilégio mais alto
; (o mouse precisa funcionar também em janelas de administrador) e liberar as portas no firewall.
; Compilado por pacote/build.sh:
;   makensis -DVERSAO=x.y.z -DSTAGE=<pasta stage> -DSAIDA=<caminho do exe> instalador.nsi
Unicode true
!ifndef VERSAO
  !error "Defina -DVERSAO=x.y.z"
!endif
!ifndef STAGE
  !error "Defina -DSTAGE=<pasta stage>"
!endif
!ifndef SAIDA
  !error "Defina -DSAIDA=<caminho do instalador>"
!endif

!include "MUI2.nsh"
!include "FileFunc.nsh"
!include "LogicLib.nsh"

!define NOME "Alequizão Remoto"
!define PASTA "AlequizaoMouse"
!define TAREFA "AlequizaoMouse"
!define LANCADOR "Alequizao Mouse.exe"
!define REG_UNINST "Software\Microsoft\Windows\CurrentVersion\Uninstall\${PASTA}"
!define REG_APP "Software\${PASTA}"
!define REGRA_UDP "Alequizao Mouse (UDP)"
!define REGRA_TCP "Alequizao Mouse (TCP)"
!define REGRA_REMOTO "Alequizao Mouse (Remoto)"

Name "${NOME}"
OutFile "${SAIDA}"
InstallDir "$LOCALAPPDATA\${PASTA}"
RequestExecutionLevel admin
SetCompressor /SOLID lzma
BrandingText "Desenvolvido por Alequizão - instagram.com/alequizao"
ShowInstDetails show
ShowUninstDetails show

VIProductVersion "${VERSAO}.0"
VIFileVersion "${VERSAO}.0"
VIAddVersionKey /LANG=1046 "ProductName" "${NOME}"
VIAddVersionKey /LANG=1046 "FileDescription" "Instalador do ${NOME}"
VIAddVersionKey /LANG=1046 "CompanyName" "Alequizão"
VIAddVersionKey /LANG=1046 "LegalCopyright" "Desenvolvido por Alequizão"
VIAddVersionKey /LANG=1046 "FileVersion" "${VERSAO}"
VIAddVersionKey /LANG=1046 "ProductVersion" "${VERSAO}"

; ---------------------------------------------------------------- aparência (MUI2)
!define MUI_ICON "${STAGE}/icone.ico"
!define MUI_UNICON "${STAGE}/icone.ico"
!define MUI_ABORTWARNING
!define MUI_ABORTWARNING_TEXT "Deseja realmente cancelar a instalação do ${NOME}?"
!define MUI_WELCOMEPAGE_TITLE "Bem-vindo ao ${NOME} ${VERSAO}"
!define MUI_WELCOMEPAGE_TEXT "Este assistente vai instalar o ${NOME}: um mouse e um teclado para vários PCs da mesma rede, com acesso remoto à tela de cada um.$\r$\n$\r$\nO programa inicia junto com o Windows, em segundo plano, e libera no firewall só as portas 47930 (UDP), 47931 e 47933 (TCP, controle remoto). Se já houver uma versão instalada, ela será atualizada e o código do grupo será mantido.$\r$\n$\r$\nClique em Avançar para continuar."
!define MUI_FINISHPAGE_TITLE "Instalação concluída"
!define MUI_FINISHPAGE_TEXT "O ${NOME} ${VERSAO} foi instalado e já está rodando.$\r$\n$\r$\nNa tela que abre, digite o mesmo código em todos os PCs.$\r$\nEmergência: Ctrl+Alt+Home traz o mouse de volta.$\r$\n$\r$\nDesenvolvido por Alequizão - instagram.com/alequizao"
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "Abrir a tela do ${NOME} agora"
!define MUI_FINISHPAGE_RUN_FUNCTION AbrirTela
!define MUI_UNCONFIRMPAGE_TEXT_TOP "O ${NOME} será removido deste PC (tarefa de início, regras do firewall e arquivos)."

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "PortugueseBR"

; ---------------------------------------------------------------- encerrar o agente que estiver rodando
!macro MATAR_PROCESSOS
  DetailPrint "Encerrando o ${NOME} em execução (se houver)..."
  nsExec::ExecToStack 'schtasks /End /TN "${TAREFA}"'
  Pop $0
  Pop $1
  ClearErrors
  nsExec::ExecToStack `powershell -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -Command "Get-CimInstance Win32_Process | Where-Object { $$_.CommandLine -like '*${PASTA}*mouse.py*' } | ForEach-Object { Stop-Process -Id $$_.ProcessId -Force -ErrorAction SilentlyContinue }"`
  Pop $0
  Pop $1
  ${If} $0 != 0
    nsExec::ExecToStack `wmic process where "commandline like '%${PASTA}%mouse.py%' and (name='pythonw.exe' or name='python.exe')" call terminate`
    Pop $0
    Pop $1
  ${EndIf}
  ClearErrors
  Sleep 1500
!macroend

!macro TIRAR_REGRAS
  nsExec::ExecToStack 'netsh advfirewall firewall delete rule name="${REGRA_UDP}"'
  Pop $0
  Pop $1
  nsExec::ExecToStack 'netsh advfirewall firewall delete rule name="${REGRA_TCP}"'
  Pop $0
  Pop $1
  nsExec::ExecToStack 'netsh advfirewall firewall delete rule name="${REGRA_REMOTO}"'
  Pop $0
  Pop $1
!macroend

Function MatarProcessos
  !insertmacro MATAR_PROCESSOS
FunctionEnd

Function un.MatarProcessos
  !insertmacro MATAR_PROCESSOS
FunctionEnd

; abre a tela sem herdar o administrador do instalador (o explorer inicia como o usuário normal)
Function AbrirTela
  Exec '"$WINDIR\explorer.exe" "$INSTDIR\${LANCADOR}"'
FunctionEnd

; ---------------------------------------------------------------- instalação
Section "Instalar" SEC_PRINCIPAL
  SectionIn RO
  SetShellVarContext current
  Call MatarProcessos

  ; versão anterior: limpa só python/ e agente/ (config.json e agente.log ficam na raiz e são preservados)
  ${If} ${FileExists} "$INSTDIR\python\*.*"
    DetailPrint "Removendo a versão anterior (o código do grupo é mantido)..."
    RMDir /r "$INSTDIR\python"
  ${EndIf}
  ${If} ${FileExists} "$INSTDIR\agente\*.*"
    RMDir /r "$INSTDIR\agente"
  ${EndIf}

  SetOutPath "$INSTDIR"
  File "${STAGE}/${LANCADOR}"
  File "${STAGE}/icone.ico"
  File /r "${STAGE}/python"
  File /r "${STAGE}/agente"

  WriteUninstaller "$INSTDIR\Desinstalar.exe"

  ; atalho no Menu Iniciar
  Delete "$SMPROGRAMS\Alequizão Mouse.lnk" ; atalho do nome antigo
  CreateShortCut "$SMPROGRAMS\${NOME}.lnk" "$INSTDIR\${LANCADOR}" "" "$INSTDIR\icone.ico" 0 SW_SHOWNORMAL "" "${NOME}"

  ; início com o Windows: tarefa agendada no logon, com privilégio mais alto
  DetailPrint "Criando a tarefa de início (${TAREFA})..."
  nsExec::ExecToStack 'schtasks /Create /F /TN "${TAREFA}" /SC ONLOGON /RL HIGHEST /TR "\"$INSTDIR\python\pythonw.exe\" \"$INSTDIR\agente\mouse.py\" --fundo"'
  Pop $0
  Pop $1
  ${If} $0 != 0
    DetailPrint "Aviso: não consegui criar a tarefa ($1)"
  ${EndIf}
  ; schtasks não roda no notebook na bateria e mata a tarefa após 72 h: corrige pelo PowerShell
  nsExec::ExecToStack `powershell -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -Command "Set-ScheduledTask -TaskName '${TAREFA}' -Settings (New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit 0 -MultipleInstances IgnoreNew -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable) | Out-Null"`
  Pop $0
  Pop $1

  ; firewall: só as portas do programa, só para o pythonw.exe dele
  DetailPrint "Liberando as portas 47930/UDP, 47931/TCP e 47933/TCP no firewall..."
  !insertmacro TIRAR_REGRAS
  nsExec::ExecToStack 'netsh advfirewall firewall add rule name="${REGRA_UDP}" dir=in action=allow protocol=UDP localport=47930 profile=any program="$INSTDIR\python\pythonw.exe"'
  Pop $0
  Pop $1
  nsExec::ExecToStack 'netsh advfirewall firewall add rule name="${REGRA_TCP}" dir=in action=allow protocol=TCP localport=47931 profile=any program="$INSTDIR\python\pythonw.exe"'
  Pop $0
  Pop $1
  nsExec::ExecToStack 'netsh advfirewall firewall add rule name="${REGRA_REMOTO}" dir=in action=allow protocol=TCP localport=47933 profile=any program="$INSTDIR\python\pythonw.exe"'
  Pop $0
  Pop $1

  ; registro do programa
  WriteRegStr HKCU "${REG_APP}" "Pasta" "$INSTDIR"
  WriteRegStr HKCU "${REG_APP}" "Versao" "${VERSAO}"
  WriteRegStr HKCU "${REG_UNINST}" "DisplayName" "${NOME}"
  WriteRegStr HKCU "${REG_UNINST}" "DisplayVersion" "${VERSAO}"
  WriteRegStr HKCU "${REG_UNINST}" "Publisher" "Alequizão"
  WriteRegStr HKCU "${REG_UNINST}" "URLInfoAbout" "https://alequizao.com/remoto/"
  WriteRegStr HKCU "${REG_UNINST}" "DisplayIcon" "$INSTDIR\icone.ico"
  WriteRegStr HKCU "${REG_UNINST}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${REG_UNINST}" "UninstallString" '"$INSTDIR\Desinstalar.exe"'
  WriteRegStr HKCU "${REG_UNINST}" "QuietUninstallString" '"$INSTDIR\Desinstalar.exe" /S'
  WriteRegDWORD HKCU "${REG_UNINST}" "NoModify" 1
  WriteRegDWORD HKCU "${REG_UNINST}" "NoRepair" 1
  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
  IntFmt $0 "0x%08X" $0
  WriteRegDWORD HKCU "${REG_UNINST}" "EstimatedSize" "$0"

  ; inicia o agente agora, em segundo plano, pela própria tarefa
  DetailPrint "Iniciando o ${NOME}..."
  nsExec::ExecToStack 'schtasks /Run /TN "${TAREFA}"'
  Pop $0
  Pop $1
  ${If} $0 != 0
    Exec '"$WINDIR\explorer.exe" "$INSTDIR\${LANCADOR}"'
  ${EndIf}
  Sleep 2000

  DetailPrint "${NOME} ${VERSAO} instalado em $INSTDIR"
SectionEnd

; ---------------------------------------------------------------- desinstalação
Section "Uninstall"
  SetShellVarContext current
  Call un.MatarProcessos

  nsExec::ExecToStack 'schtasks /Delete /F /TN "${TAREFA}"'
  Pop $0
  Pop $1
  !insertmacro TIRAR_REGRAS

  Delete "$SMPROGRAMS\${NOME}.lnk"
  DeleteRegKey HKCU "${REG_UNINST}"
  DeleteRegKey HKCU "${REG_APP}"

  ; tira tudo, inclusive config.json (o código nunca foi gravado em texto) e a janela do Edge
  RMDir /r "$INSTDIR"
SectionEnd
