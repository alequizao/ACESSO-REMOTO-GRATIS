; Alequizão Remoto — desenvolvido por Alequizão (instagram.com/alequizao)
; Lançador: exe mínimo que só chama
;   "<pasta>\python\pythonw.exe" "<pasta>\agente\mouse.py" <parâmetros recebidos>
; Compilado por pacote/build.sh:  makensis -DVERSAO=x.y.z -DSTAGE=<pasta stage> lancador.nsi
Unicode true
!ifndef VERSAO
  !error "Defina -DVERSAO=x.y.z"
!endif
!ifndef STAGE
  !error "Defina -DSTAGE=<pasta stage>"
!endif

!include "FileFunc.nsh"

Name "Alequizão Remoto"
OutFile "${STAGE}\Alequizao Mouse.exe"
Icon "${STAGE}\icone.ico"
SilentInstall silent
RequestExecutionLevel user
SetCompressor lzma
AutoCloseWindow true
ShowInstDetails nevershow
CRCCheck off

VIProductVersion "${VERSAO}.0"
VIFileVersion "${VERSAO}.0"
VIAddVersionKey /LANG=1046 "ProductName" "Alequizão Remoto"
VIAddVersionKey /LANG=1046 "FileDescription" "Alequizão Remoto"
VIAddVersionKey /LANG=1046 "CompanyName" "Alequizão"
VIAddVersionKey /LANG=1046 "LegalCopyright" "Desenvolvido por Alequizão"
VIAddVersionKey /LANG=1046 "Comments" "Desenvolvido por Alequizão - instagram.com/alequizao"
VIAddVersionKey /LANG=1046 "FileVersion" "${VERSAO}"
VIAddVersionKey /LANG=1046 "ProductVersion" "${VERSAO}"
VIAddVersionKey /LANG=1046 "OriginalFilename" "Alequizao Mouse.exe"

Section
  ; parâmetros recebidos (ex.: --fundo) são repassados ao mouse.py
  ${GetParameters} $0
  SetOutPath "$EXEDIR"
  IfFileExists "$EXEDIR\python\pythonw.exe" +3 0
    MessageBox MB_OK|MB_ICONSTOP "Instalação incompleta: não encontrei python\pythonw.exe ao lado do Alequizão Remoto.$\r$\nReinstale o programa."
    Abort
  Exec '"$EXEDIR\python\pythonw.exe" "$EXEDIR\agente\mouse.py" $0'
SectionEnd
