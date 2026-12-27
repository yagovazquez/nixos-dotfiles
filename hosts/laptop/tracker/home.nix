# Installs `tracker` (see ./default.nix) and its window: Super+G opens it, or
# goes to it if it's already open, and it opens by itself once per boot.
{ config, lib, pkgs, ... }:

let
  tracker = pkgs.callPackage ./. { };

  # What Hyprland starts doesn't get the shell's NIX_THEME_* (home/theme.nix).
  theme = lib.filterAttrs (name: _: lib.hasPrefix "NIX_THEME_" name) config.home.sessionVariables;
in
{
  home.packages = [
    tracker

    (pkgs.writeShellApplication {
      name = "tracker-window";
      runtimeInputs = with pkgs; [ tracker kitty hyprland jq coreutils ];
      runtimeEnv = theme;
      text = ''
        # Usage: tracker-window [--once-per-boot]
        if [ "''${1:-}" = "--once-per-boot" ]; then
          # Logging out and in again, without a reboot, doesn't reopen it.
          state="''${XDG_STATE_HOME:-$HOME/.local/state}/tracker"
          boot="$(cat /proc/sys/kernel/random/boot_id)"
          [ "$(cat "$state/last-boot" 2>/dev/null || true)" = "$boot" ] && exit 0
          mkdir -p "$state"
          echo "$boot" > "$state/last-boot"
        fi

        if hyprctl clients -j | jq -e 'any(.class == "tracker")' >/dev/null; then
          hyprctl dispatch "hl.dsp.focus({ window = 'class:^(tracker)$' })"
        else
          exec kitty --class tracker --title Tracker tracker
        fi
      '';
    })
  ];

  # For the launcher (Super+P).
  xdg.desktopEntries.tracker = {
    name = "Tracker";
    comment = "Study time and habits";
    exec = "tracker-window";
    icon = "${../icons/tracker.svg}";
    categories = [ "Utility" ];
    settings = {
      Keywords = "habits;heatmap;";
      StartupWMClass = "tracker";
    };
  };

  my.hyprland.extraConfig = ''

    -- Tracker (hosts/laptop/tracker/home.nix)
    hl.window_rule({
        name = "tracker",
        match = { class = "^(tracker)$" },
        float = true,
        size = "1180 700",
        center = true,
    })
    hl.bind(mainMod .. " + G", hl.dsp.exec_cmd("tracker-window"))
    hl.on("hyprland.start", function()
        hl.exec_cmd("tracker-window --once-per-boot")
    end)
  '';
}
