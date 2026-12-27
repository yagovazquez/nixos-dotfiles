# Installs `german` (see ./default.nix), opened with Super+D, and `artikel`, the
# der/die/das game, with Super+Shift+D.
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

  # `<name>-window`: opens the program, or goes to it if it's already open.
  window = name: open: pkgs.writeShellApplication {
    name = "${name}-window";
    runtimeInputs = with pkgs; [ german kitty hyprland jq ];
    runtimeEnv = theme;
    text = ''
      if hyprctl clients -j | jq -e 'any(.class == "${name}")' >/dev/null; then
        hyprctl dispatch "hl.dsp.focus({ window = 'class:^(${name})$' })"
      else
        ${open}
      fi
    '';
  };

  # What Hyprland starts doesn't get the shell's NIX_THEME_* (home/theme.nix).
  theme = lib.filterAttrs (name: _: lib.hasPrefix "NIX_THEME_" name) config.home.sessionVariables;
in
{
  home.packages = [
    german

    # GERMAN_WINDOW: it may hide itself while a video plays.
    (window "german" "export GERMAN_WINDOW=1; exec kitty --class german --title German german")
    (window "artikel" "exec kitty --class artikel --title 'Der Die Das' -o font_size=17 artikel")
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

  xdg.desktopEntries.artikel = {
    name = "Der Die Das";
    comment = "Three minutes of German genders";
    exec = "artikel-window";
    icon = "${../icons/artikel.svg}";
    categories = [ "Education" "Game" ];
    settings = {
      Keywords = "german;artikel;gender;género;";
      StartupWMClass = "artikel";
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
    hl.window_rule({
        name = "artikel",
        match = { class = "^(artikel)$" },
        float = true,
        size = "1000 640",
        center = true,
    })
    hl.bind(mainMod .. " + SHIFT + D", hl.dsp.exec_cmd("artikel-window"))
  '';
}
