{config, pkgs, lib, ... }:
{

  services.greetd.enable = true;
  services.greetd.settings = {
    default_session = {
      # mkDefault: a host with more than one session (the PC) replaces this
      # with a greeter that lets you pick.
      # No dbus-run-session: systemd already starts the session bus, and a
      # second one would hide user services and apps from each other.
      # It runs as the `greeter` user (the default), which owns tuigreet's cache.
      command = lib.mkDefault "tuigreet --remember --time --cmd start-hyprland";
    };
  };

  programs.hyprland = {
    enable = true;
    xwayland.enable = true;
  };

  xdg.portal = {
    enable = true;
    xdgOpenUsePortal = true;
    extraPortals = [ pkgs.xdg-desktop-portal-gtk pkgs.xdg-desktop-portal-hyprland ];
  };


  services.xserver.enable = true;

  # Trash, removable drives and network folders in Thunar (home/programs/gtk.nix).
  services.gvfs.enable = true;


}
