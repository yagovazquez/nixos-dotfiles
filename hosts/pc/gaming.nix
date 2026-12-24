# PC ONLY: games.
{ pkgs, ... }:

{
  programs.steam = {
    enable = true;
    # Community Proton build; runs some games stock Proton doesn't.
    # Choose it per game: Properties → Compatibility.
    extraCompatPackages = [ pkgs.proton-ge-bin ];
  };

  # Add `gamemoderun %command%` to a game's Steam launch options to put the
  # CPU in performance mode while it runs.
  programs.gamemode.enable = true;
  # Its polkit rule only lets this group change the CPU governor.
  users.users.agallas.extraGroups = [ "gamemode" ];

  # Spanish ISPs block Cloudflare IPs during LaLiga matches; the Plutonium
  # updater's CDN (cdn.plutoniummod.com) falls on them and fails with
  # "Connection timed out". Pin it to a Cloudflare IP that isn't blocked.
  # Remove this if Plutonium moves its CDN off Cloudflare.
  # # # networking.hosts."104.26.15.172" = [ "cdn.plutoniummod.com" ];

  # Run AppImages directly (double-click, or ./game.AppImage).
  programs.appimage = {
    enable = true;
    binfmt = true;
  };

  environment.systemPackages = with pkgs; [
    steam-run # `steam-run ./game` for Linux games downloaded from the web
    heroic    # GOG / Epic / Amazon launcher
    lutris    # everything else, Windows installers included
    qbittorrent
    proton-vpn
    prismlauncher
  ];
}
