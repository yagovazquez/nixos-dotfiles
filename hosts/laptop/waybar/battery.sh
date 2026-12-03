# Waybar custom/battery: one total for both packs (BAT0 internal, BAT1
# external); per-pack detail, time left and maxcharge state in the tooltip.
# Runs as a writeShellApplication (hosts/laptop/power.nix): strict mode, jq on PATH.

PS=/sys/class/power_supply

rd() { cat "$1" 2>/dev/null || echo 0; }
# µWh / µW -> "12.3"
dec() { echo "$(($1 / 1000000)).$(($1 / 100000 % 10))"; }
# minutes -> "3h 07m"
hm() { printf '%dh %02dm' $(($1 / 60)) $(($1 % 60)); }

ac=$(rd "$PS/AC/online")
sum_now=0 sum_full=0 dis_pwr=0 chg_pwr=0 to_target=0
charging=0 discharging=0 maxcharge=0
packs=""

for b in BAT0 BAT1; do
  d=$PS/$b
  [ -d "$d" ] || continue
  now=$(rd "$d/energy_now")
  full=$(rd "$d/energy_full")
  pwr=$(rd "$d/power_now")
  cap=$(rd "$d/capacity")
  status=$(rd "$d/status")
  start=$(rd "$d/charge_control_start_threshold")
  stop=$(rd "$d/charge_control_end_threshold")

  sum_now=$((sum_now + now))
  sum_full=$((sum_full + full))
  [ "$stop" -ge 100 ] && maxcharge=1

  case $status in
    Charging)
      charging=1
      chg_pwr=$((chg_pwr + pwr))
      target=$((full * stop / 100))
      [ "$target" -gt "$now" ] && to_target=$((to_target + target - now))
      detail="charging $(dec "$pwr") W"
      ;;
    Discharging)
      discharging=1
      dis_pwr=$((dis_pwr + pwr))
      detail="discharging $(dec "$pwr") W"
      ;;
    "Not charging") detail="idle" ;;
    *) detail=$(echo "$status" | tr '[:upper:]' '[:lower:]') ;;
  esac

  if [ "$b" = BAT0 ]; then label="INT"; else label="EXT"; fi
  packs+="$label ($b): ${cap}%  $detail, limit ${start}-${stop}%"$'\n'
done

if [ "$sum_full" -eq 0 ]; then
  jq -cn '{text: "BAT: ?", tooltip: "No battery found", class: "critical"}'
  exit 0
fi

pct=$((sum_now * 100 / sum_full))

if [ "$charging" = 1 ]; then
  prefix="BAT CHR"
  class="charging"
  if [ "$chg_pwr" -gt 0 ]; then
    timeline="Charged to the limit in: $(hm $((to_target * 60 / chg_pwr)))"
  else
    timeline="Charging"
  fi
elif [ "$ac" = 1 ]; then
  prefix="BAT AC"
  class="plugged"
  timeline="On AC, holding at the charge limit"
else
  prefix="BAT"
  if [ "$pct" -le 10 ]; then class="critical"
  elif [ "$pct" -le 30 ]; then class="warning"
  else class="good"; fi
  if [ "$discharging" = 1 ] && [ "$dis_pwr" -gt 0 ]; then
    timeline="Time left: $(hm $((sum_now * 60 / dis_pwr)))"
  else
    timeline="Time left: estimating..."
  fi
fi

if [ "$maxcharge" = 1 ]; then
  mc="Maxcharge: ON, charging to 100%"$'\n'"  normalcharge (or a reboot) goes back to 75-80%"
else
  mc="Maxcharge: off"$'\n'"  maxcharge charges both packs to 100% (needs AC)"
fi

tooltip="Total: ${pct}%  ($(dec "$sum_now") of $(dec "$sum_full") Wh)"$'\n'
tooltip+="$packs"
tooltip+="$timeline"$'\n\n'
tooltip+="$mc"

jq -cn --arg text "$prefix: ${pct}%" --arg tooltip "$tooltip" --arg class "$class" \
  --argjson percentage "$pct" '{$text, $tooltip, $class, $percentage}'
