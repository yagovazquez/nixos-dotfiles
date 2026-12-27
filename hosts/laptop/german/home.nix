# Installs `german` (see ./default.nix); Super+D opens it, or goes to it if
# it's already open.
{ config, lib, pkgs, unstablePkgs, ... }:

let
  german = pkgs.callPackage ./. {
    tracker = pkgs.callPackage ../tracker { }; # the time you watch is logged there
    # YouTube changes often and breaks old versions, so take the newest of the
    # two channels; stable gets yt-dlp updates too and is sometimes ahead.
    yt-dlp = if lib.versionOlder pkgs.yt-dlp.version unstablePkgs.yt-dlp.version then unstablePkgs.yt-dlp else pkgs.yt-dlp;
  };

  # Its usual port, 8765, is taken by Daily English (start-daily-english).
  # german/anki.py uses this one.
  ankiConnect = pkgs.runCommand "anki-connect-8766" { nativeBuildInputs = [ pkgs.jq ]; } ''
    cp -r ${pkgs.ankiAddons.anki-connect}/share/anki/addons/anki-connect $out
    chmod -R u+w $out
    jq '.webBindPort = 8766' $out/config.json > config.json
    mv config.json $out/config.json
  '';

  # What Hyprland starts doesn't get the shell's NIX_THEME_* (home/theme.nix).
  theme = lib.filterAttrs (name: _: lib.hasPrefix "NIX_THEME_" name) config.home.sessionVariables;
in
{
  home.packages = [
    german

    (pkgs.writeShellApplication {
      name = "german-window";
      runtimeInputs = with pkgs; [ german kitty hyprland jq ];
      runtimeEnv = theme;
      text = ''
        if hyprctl clients -j | jq -e 'any(.class == "german")' >/dev/null; then
          hyprctl dispatch "hl.dsp.focus({ window = 'class:^(german)$' })"
        else
          export GERMAN_WINDOW=1 # it may hide itself while a video plays
          exec kitty --class german --title German german
        fi
      '';
    })
  ];

  # For the launcher (Super+P).
  xdg.desktopEntries.german = {
    name = "German";
    comment = "Watch Easy German and save words to Anki";
    exec = "german-window";
    icon = "${../icons/german.svg}";
    categories = [ "Education" ];
    settings = {
      Keywords = "deutsch;alemán;video;";
      StartupWMClass = "german";
    };
  };

  # AnkiConnect lets `german` add cards through Anki itself while it's open.
  # It only listens on this machine (127.0.0.1:8766). `recursive` keeps the
  # folder writable, because Anki stores the add-on's settings in it.
  home.file.".local/share/Anki2/addons21/AnkiConnect" = {
    source = ankiConnect;
    recursive = true;
  };

  my.hyprland.extraConfig = ''

    -- German (hosts/laptop/german/home.nix)
    hl.window_rule({
        name = "german",
        match = { class = "^(german)$" },
        float = true,
        size = "1180 700",
        center = true,
    })
    hl.bind(mainMod .. " + D", hl.dsp.exec_cmd("german-window"))
  '';
}
