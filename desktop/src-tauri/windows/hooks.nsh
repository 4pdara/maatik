; Tell Windows that the icons may have changed. Without it Explorer goes on showing the icon it
; remembers for Maatik.exe: after 0.1.2 a pin came up with the old logo and then blank (23.12.2026).
; 0x08000000 = SHCNE_ASSOCCHANGED, 0x1000 = SHCNF_FLUSH.
!macro NSIS_HOOK_POSTINSTALL
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0x1000, p 0, p 0)'
!macroend

!macro NSIS_HOOK_POSTUNINSTALL
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0x1000, p 0, p 0)'
!macroend
