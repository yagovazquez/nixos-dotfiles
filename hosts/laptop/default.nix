# LAPTOP ONLY. Nothing in this folder ever reaches the PC.
{ pkgs, ... }:

{
  imports = [
    ./hardware-configuration.nix
    ./remote-builder.nix
  ];

  # Laptop-only home-manager bits (monitors, battery in waybar, ...).
  home-manager.users.agallas.imports = [ ./home.nix ];

  networking.hostName = "laptop";

  # VA-API driver for the HD 620 (Kaby Lake), so video decodes on the GPU:
  # Moonlight, browsers, mpv. Without it they all decode on the CPU.
  hardware.graphics.extraPackages = [ pkgs.intel-media-driver ];
  environment.sessionVariables.LIBVA_DRIVER_NAME = "iHD";

  # GTK >= 4.20 on Wayland leaves dead keys to an input method (ibus/fcitx).
  # None runs here, so use the built-in one; otherwise no accents in ghostty.
  environment.sessionVariables.GTK_IM_MODULE = "simple";

  # BIOS/EC firmware updates from LVFS (fwupdmgr). Added 2026-11 to try a
  # newer BIOS for the internal battery (BAT0) staying at "Not charging".
  services.fwupd.enable = true;

  # TLP: battery care + power profiles (performance on AC, balanced on battery).
  # Charge only below 75% and stop at 80% on both packs, so a docked laptop
  # doesn't sit at 100% (high cell voltage is what ages lithium the most).
  # `maxcharge` / `normalcharge` (hosts/laptop/power.nix) lift / restore this.
  services.tlp = {
    enable = true;
    settings = {
      START_CHARGE_THRESH_BAT0 = 75;
      STOP_CHARGE_THRESH_BAT0 = 80;
      START_CHARGE_THRESH_BAT1 = 75;
      STOP_CHARGE_THRESH_BAT1 = 80;
    };
  };

  # For the ESP32 usage
  services.udev.packages = with pkgs; [ platformio-core.udev ];

  # The NixOS release this machine was first installed with. Never change it
  # (it is NOT the release you're running; that's set in flake.nix).
  system.stateVersion = "25.05"; # Did you read the comment?
}
