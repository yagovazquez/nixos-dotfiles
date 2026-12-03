# LAPTOP ONLY (home-manager): battery + TLP power profile in waybar, and the
# aliases to drive TLP (configured in hosts/laptop/default.nix).
{ pkgs, lib, ... }:

let
  mkScript = name: file: lib.getExe (pkgs.writeShellApplication {
    inherit name;
    runtimeInputs = with pkgs; [ coreutils jq ];
    text = builtins.readFile file;
  });

  # Waybar refreshes a custom module on SIGRTMIN+<signal> (custom/timer uses 5).
  refreshProfile = "pkill -RTMIN+6 waybar";
  refreshBattery = "pkill -RTMIN+7 waybar";
in
{
  programs.zsh.shellAliases = {
    # Charge both packs to 100% once (TLP refuses on battery). Lasts until
    # `normalcharge` or the next boot, which restore the 75-80% limits.
    maxcharge = "sudo tlp fullcharge BAT0; sudo tlp fullcharge BAT1; ${refreshBattery}";
    normalcharge = "sudo tlp setcharge BAT0; sudo tlp setcharge BAT1; ${refreshBattery}";

    # Power profile. TLP picks it by itself (performance on AC, balanced on
    # battery); these override it until `automode`, a reboot or the next unplug.
    normalmode = "sudo tlp performance; ${refreshProfile}";
    savemode = "sudo tlp power-saver; ${refreshProfile}";
    automode = "sudo tlp start; ${refreshProfile}";
  };

  programs.waybar.settings.mainBar = {
    "custom/power-profile" = {
      exec = mkScript "waybar-power-profile" ./waybar/power-profile.sh;
      "return-type" = "json";
      interval = 5;
      signal = 6;
    };

    # Replaces the shared battery#internal / battery#external pair with one total.
    "custom/battery" = {
      exec = mkScript "waybar-battery" ./waybar/battery.sh;
      "return-type" = "json";
      interval = 15;
      signal = 7;
    };
  };

  # Appended after home/configs/waybar/style.css, reusing its colors.
  programs.waybar.style = lib.mkAfter ''

    /* Laptop-only modules (hosts/laptop/power.nix) */
    #custom-battery,
    #custom-power-profile {
      padding: 0 6px;
      margin: 0 2px;
      border-left: 1px solid transparent;
    }
    #custom-timer + #custom-power-profile,
    #custom-battery + #backlight {
      border-left-color: @separator;
    }

    #custom-battery.good     { color: @good; }
    #custom-battery.warning  { color: @warn; }
    #custom-battery.critical { color: @urgent; }
    #custom-battery.charging,
    #custom-battery.plugged  { color: @charging; }

    #custom-power-profile.balanced    { color: @good; }
    #custom-power-profile.power-saver { color: @warn; }
    #custom-power-profile.unknown     { color: @muted; }

    #custom-battery:hover,
    #custom-power-profile:hover {
      background: @hover;
      border-radius: 8px;
    }
  '';
}
