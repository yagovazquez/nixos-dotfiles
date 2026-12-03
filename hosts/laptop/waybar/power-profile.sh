# Waybar custom/power-profile: the TLP profile in use, with the aliases to
# change it in the tooltip. Runs as a writeShellApplication (hosts/laptop/power.nix).
#
# TLP writes "<profile> <power source>" to /run/tlp/last_pwr:
#   profile 0 = performance, 1 = balanced, 2 = power-saver; source 0 = AC, 1 = battery.
# TLP picks profile = source by itself, so a mismatch means one was set by hand.

f=/run/tlp/last_pwr

if [ ! -r "$f" ]; then
  jq -cn '{text: "PWR: ?", tooltip: "TLP has not run yet (no /run/tlp/last_pwr)", class: "unknown"}'
  exit 0
fi

read -r pp ps < "$f"

case $pp in
  0) name=performance short=PERF ;;
  1) name=balanced short=BAL ;;
  2) name=power-saver short=SAVE ;;
  *) name=unknown short="?" ;;
esac
if [ "$ps" = 0 ]; then src="on AC"; else src="on battery"; fi
if [ "$pp" = "$ps" ]; then how="automatic"; else how="set by hand"; fi

tooltip="Power profile: $name ($how, $src)

performance   normal, full speed (automatic on AC)
balanced      light power saving (automatic on battery)
power-saver   maximum battery life, slower

normalmode    switch to performance
savemode      switch to power-saver
automode      back to automatic (follows the charger)"

jq -cn --arg text "PWR: $short" --arg tooltip "$tooltip" --arg class "$name" \
  '{$text, $tooltip, $class}'
