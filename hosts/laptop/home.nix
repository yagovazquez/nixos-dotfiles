# LAPTOP ONLY home-manager config, layered on top of the shared home/home.nix.
{ config, pkgs, ... }:

{
  imports = [ ./power.nix ./screen-record.nix ./pc-menu.nix ./tracker/home.nix ./german/home.nix ./gamepad/home.nix ];

  # Release of the first home-manager install on this machine. Never change it.
  home.stateVersion = "25.05";

  home.packages = [
    # Watch the PC's screen / play its games, streamed by Sunshine
    # (hosts/pc/remote.nix). Add the host by hand: `pc`.
    pkgs.moonlight-qt

    # Rebuild the PC from the laptop: pushes to GitHub, then over SSH the PC
    # pulls into its own ~/nix-config and builds there. That keeps the PC's
    # clone in sync and nothing PC-only is ever downloaded onto the laptop.
    (pkgs.writeShellApplication {
      name = "deploy-pc";
      runtimeInputs = with pkgs; [ git openssh ];
      text = ''
        # Usage: deploy-pc [switch|test|boot]   (default: switch)
        action="''${1:-switch}"
        repo="$HOME/nix-config"

        if [ -n "$(git -C "$repo" status --porcelain)" ]; then
          echo "Uncommitted changes in $repo; commit them first (the PC only sees what's pushed)." >&2
          exit 1
        fi

        git -C "$repo" push
        # --no-rebase: with pull.rebase on, git refuses to pull over local edits,
        # and the wallpaper picker leaves hyprpaper.conf edited on the PC.
        ssh -t pc "cd ~/nix-config && git pull --ff-only --no-rebase"
        # The startpage isn't in git (.gitignore), so it goes separately.
        page=nix-config/home/configs/firefox/startpage/index.html
        scp -pq "$HOME/$page" "pc:$page"
        ssh -t pc "cd ~/nix-config && sudo nixos-rebuild $action --flake path:\$HOME/nix-config"
      '';
    })
  ];

  # Launcher entry (Super+P) for a program that lives with its Anki decks, not
  # in this repo. It opens in the browser.
  xdg.desktopEntries.daily-english = {
    name = "Daily English";
    comment = "Shadowing and pronunciation practice";
    exec = "\"${config.home.homeDirectory}/Desktop/Documents/anki things/english/start-daily-english\"";
    icon = "${./icons/daily-english.svg}";
    categories = [ "Education" ];
    settings.Keywords = "inglés;shadowing;pronunciation;";
  };

  # Start Sunshine on the PC before opening Moonlight (hosts/pc/remote.nix), and
  # stop it when done. While it runs, the PC's monitor is off (virtual screen).
  programs.zsh.shellAliases.empezar = "ssh pc start-sunshine";
  programs.zsh.shellAliases.terminar = "ssh pc systemctl --user stop sunshine";

  # Cursor a bit bigger than the shared default (22) on the new 1920x1080 panel.
  my.hyprland.cursorSize = 28;

  # Spliced into home/configs/hypr/hyprland.lua in place of __MONITORS__.
  my.hyprland.monitors = ''
    -- 1920x1080 on 14" is ~157 DPI: scale 1.25 gives a 1536x864 logical desktop at
    -- full native sharpness. Positions are in logical px, so the 1920-wide AOC is
    -- centred above it at x = (1536 - 1920) / 2 = -192.
    hl.monitor({ output = "eDP-1", mode = "1920x1080@60", position = "0x0", scale = "1.25" })
    hl.monitor({ output = "desc:AOC 24G2W1G4 0x00009CC8", mode = "preferred", position = "-192x-1080", scale = "1" })
  '';

  # Only a laptop has a battery, a power profile and a backlight to show
  # (custom/battery and custom/power-profile come from ./power.nix).
  programs.waybar.settings.mainBar."modules-left" = [ "hyprland/workspaces" "cpu" "memory" "custom/timer" "custom/power-profile" ];
  programs.waybar.settings.mainBar."modules-right" = [ "custom/battery" "backlight" "pulseaudio" "network" ];
}
