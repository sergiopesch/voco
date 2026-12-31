#!/bin/bash
# bind.sh KEY : one Cinnamon custom shortcut. The list must change for Cinnamon to rebind.
B=/org/cinnamon/desktop/keybindings/custom-keybindings/custom0/
S=org.cinnamon.desktop.keybindings.custom-keybinding:$B
gsettings set org.cinnamon.desktop.keybindings custom-list "[]"; sleep .2
gsettings set $S name voco; gsettings set $S command "/share/toggle.sh"; gsettings set $S binding "['<Super>x','<Super><Shift>x']"
gsettings set org.cinnamon.desktop.keybindings custom-list "['custom0','__dummy__']"; sleep .6
